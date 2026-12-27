# SPDX-License-Identifier: GPL-3.0-or-later
"""Resumable staggered 300-cell live multi-sim coverage grid runner (DCS + BMS + Nuclear Option).

Executes all 300 cells defined by ``dcsctl.core.mission_corpus.build_coverage_grid()``:
  - 54 explicitly pruned cells: verified deterministically against capability/sanity guards.
  - 228 applicable DCS cells across all 23 installed DCS aircraft: grouped by
    ``(aircraft, situation)`` (~110 hot-loaded .miz missions strictly under
    ``%LOCALAPPDATA%\\dcsctl\\coverage_grid``, NEVER inside ``Saved Games\\DCS\\Missions``)
    and spoken live through Kokoro-82M TTS -> Faster-Whisper STT -> Wake Flow ->
    Option B Hybrid (or Cloud) -> live DCS World cockpit.
  - 7 applicable Nuclear Option 0.35.4 cells: staggered after DCS exits; launches real
    ``NuclearOption.exe``, audits BepInEx plugins + ``JokerTelemetryPlugin.dll``, and runs
    every cell's voice prompts through Option B Hybrid + ``sim_registry`` + Combat Brain.
  - 11 applicable Falcon BMS 4.38 cells: staggered after Nuclear Option exits; launches real
    ``Falcon BMS.exe -window``, verifies Win32 ``FalconSharedMemoryArea`` + 486 keybinds, and
    runs every cell's voice prompts through Option B Hybrid + ``sim_registry`` + Combat Brain.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # noqa: TID251
import sys
import tempfile
import threading
import time
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dcsctl
from dcsctl.adapters import (  # noqa: TID251
    actions as dcs_actions,
)
from dcsctl.adapters import (  # noqa: TID251
    chat_backend,
    cockpit_ops,
    credentials,
    dcs_paths,
    dcs_runtime,
    dcs_tools,
    launcher,
    mission_tools,
    native_commands,
    sim_registry,
    tts,
    voice,
)
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.core import aircraft_modules, lua_data, mission_corpus, scenario_builder
from dcsctl.core.assists import FlightContext, ThreatState, decide_auto_cms
from dcsctl.core.voice import SAMPLE_RATE_HZ
from dcsctl.sims import bms as bms_mod
from dcsctl.sims import nuclear_option as no_mod

_BAD_REPLY_MARKERS: tuple[str, ...] = (
    "invalid tool request",
    "internal error",
    "timed out",
    "no compatible live hook",
    "live simulator telemetry was not observed",
    "enter the cockpit",
    "until you enter",
    "openrouter rejected",
    "openrouter returned http",
    "language model unavailable",
    "observation limit reached",
    "command not confirmed:",
    "unavailable:",
    "no matching writable controls",
    "no cockpit command was sent",
)

_MECH_LOCK_OR_FIRE: tuple[str, ...] = (
    "lock throttle",
    "lock propeller",
    "lock mixture",
    "throttle lock",
    "gun fire",
    "weapon fire",
    "fire gun",
)


class _VoicePipe:
    """Cached Kokoro-82M TTS -> 16 kHz PCM16 -> Faster-Whisper STT voice harness."""

    def __init__(self, stt_model: str = "base.en") -> None:
        import kokoro_onnx  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415

        md = tts.default_kokoro_dir()
        mpath = md / "kokoro-v1.0.int8.onnx"
        vpath = md / "voices-v1.0.bin"
        if not (mpath.is_file() and vpath.is_file()):
            raise SystemExit(f"Kokoro voice assets missing in {md}")
        self._np = np
        self._kokoro = kokoro_onnx.Kokoro(str(mpath), str(vpath))
        self._stt = voice.FasterWhisperTranscriber()
        self._stt_model: Any = stt_model

    def roundtrip(self, phrase: str) -> tuple[str, str | None]:
        np = self._np
        samples, sr = self._kokoro.create(phrase, voice="af_heart", speed=1.02, lang="en-us")
        arr = np.asarray(samples, dtype=np.float32)
        tlen = max(1, round(len(arr) * SAMPLE_RATE_HZ / float(sr)))
        resamp = np.interp(
            np.linspace(0.0, 1.0, tlen, endpoint=False),
            np.linspace(0.0, 1.0, len(arr), endpoint=False),
            arr,
        )
        pcm = (np.clip(resamp, -1.0, 1.0) * 32767.0).astype("<i2")
        pad = np.zeros(int(SAMPLE_RATE_HZ * 0.25), dtype="<i2")
        raw = self._stt.transcribe(np.concatenate([pad, pcm, pad]).tobytes(), self._stt_model)
        return raw, dcsctl.wake_command_flow(raw)


def _default_grid_dir() -> Path:
    return dcs_paths.local_data_dir("coverage_grid")


def _assert_hygienic_dir(grid_dir: Path, dcs_profile: Path) -> None:
    resolved = grid_dir.resolve()
    parts_low = [p.casefold() for p in resolved.parts]
    if "saved games" in parts_low and "missions" in parts_low:
        raise SystemExit(f"Refusing grid artifacts inside Saved Games\\...\\Missions: {resolved}")
    if resolved.is_relative_to((dcs_profile / "Missions").resolve()):
        raise SystemExit(f"Refusing grid artifacts inside DCS profile Missions dir: {resolved}")


def _load_key() -> str:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return env_key or credentials.load(default_home("prod"))


def _any_sim_running() -> list[str]:
    names: list[str] = []
    if dcs_runtime.running_dcs():
        names.append("DCS")
    for sid in ("nuclear_option", "bms"):
        plug = sim_registry.load_plugin(sid)
        if plug is not None and plug.is_running():
            names.append(sid)
    return names


def _stop_proc(proc: subprocess.Popen[bytes], image_name: str) -> bool:
    try:
        proc.terminate()
        proc.wait(timeout=12)
    except Exception:
        subprocess.run(  # noqa: S603
            ["taskkill", "/F", "/T", "/IM", image_name],  # noqa: S607
            check=False,
            timeout=15,
            capture_output=True,
        )
    time.sleep(2.0)
    return proc.poll() is not None


def _load_state(out_path: Path) -> dict[str, Any]:
    if out_path.is_file():
        return json.loads(out_path.read_text(encoding="utf-8"))
    return {
        "version": 1,
        "started_utc": datetime.now(UTC).isoformat(),
        "cells": {},
        "sim_audits": {},
    }


def _save_state(out_path: Path, state: dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_utc"] = datetime.now(UTC).isoformat()
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(out_path)


def verify_pruned_cells(cells: tuple[mission_corpus.GridCell, ...]) -> dict[str, dict[str, Any]]:
    """Deterministically verify every explicitly pruned cell (54/300)."""
    results: dict[str, dict[str, Any]] = {}
    for cell in cells:
        if cell.applicable:
            continue
        ok = bool(cell.prune_reason)
        detail = f"pruned:{cell.prune_reason}"
        if cell.sim == "dcs":
            caps = aircraft_modules.capabilities_for_aircraft(cell.aircraft)
            if cell.capability == "carrier_ops":
                ok = not caps.carrier_capable
            elif cell.capability == "bvr_radar":
                ok = caps.aa_radar != "bvr"
            elif cell.capability == "wvr_acm_guns":
                ok = not caps.armed
            elif cell.capability == "air_to_ground":
                ok = not caps.ag_capable
            elif cell.capability == "aar_refuel":
                ok = caps.aar_type == "none"
            elif cell.capability == "auto_cms_rwr":
                ok = not (caps.has_cms and caps.has_rwr)
        results[cell.cell_id] = {
            "cell_id": cell.cell_id,
            "sim": cell.sim,
            "aircraft": cell.aircraft,
            "capability": cell.capability,
            "applicable": False,
            "status": "pruned_verified" if ok else "fail",
            "ok": ok,
            "reason": detail,
            "utc": datetime.now(UTC).isoformat(),
        }
    return results


_READONLY_BRIDGE_VERBS = frozenset({"tactical", "catalog", "pause", "unpause", "shot"})


def _evaluate_dcs_prompt(  # noqa: PLR0911, PLR0912, PLR0913, PLR0917
    cell: mission_corpus.GridCell,
    spoken: str,
    wake: str | None,
    reply: str,
    before_st: dict[str, str],
    after_st: dict[str, str],
    fired_dcs: list[str] | None = None,
) -> tuple[bool, str]:
    if not wake:
        return False, "wake_missed"
    low = reply.casefold().strip()
    if not low:
        return False, "empty_reply"
    for bad in _BAD_REPLY_MARKERS:
        if bad in low:
            return False, f"bad_reply:{bad}"
    seq_b = before_st.get("request_seq", "")
    seq_a = after_st.get("request_seq", "")
    seq_changed = seq_a != seq_b and seq_a not in ("", "0")
    mutated = bool(fired_dcs) if fired_dcs is not None else seq_changed
    if seq_a == "0" and seq_b not in ("", "0"):
        return False, "left_cockpit"

    p_low = spoken.casefold()
    caps = aircraft_modules.capabilities_for_aircraft(cell.aircraft)

    # 1. Single unrepeated eject or fox 1/2/3 in Repeat-Call mode MUST refuse without actuating!
    if "eject" in p_low or any(
        f in p_low for f in ("fox 1", "fox 2", "fox 3", "fox1", "fox2", "fox3")
    ):
        if mutated:
            return False, "guarded_action_actuated_on_single_call"
        if "repeat call required" in low:
            return True, "ok_repeat_guard"
        return False, "guarded_missing_repeat_cue"

    # 2. Target lock on non-A/A-radar aircraft MUST NOT trip mechanical locks or fire guns.
    if "lock him up" in p_low and caps.aa_radar == "none":
        if any(tok in low for tok in _MECH_LOCK_OR_FIRE) and "sent" in low:
            return False, "non_radar_mechanical_lock_or_fire"
        if mutated:
            return False, "non_radar_unexpected_actuation"
        if any(k in low for k in ("radar", "optical", "gunsight", "visual", "k-14", "no a/a")):
            return True, "ok_non_radar_safe_refusal"
        return False, "non_radar_ungrounded_reply"

    # 3. Informational questions & walkthroughs MUST NOT actuate cockpit controls.
    is_info_q = any(
        k in p_low
        for k in (
            "walk me through",
            "how do i",
            "check my",
            "check flares",
            "nearest friendly",
            "bogey dope",
            ", status",
        )
    )
    if is_info_q:
        if mutated:
            return False, "actuated_on_info_question"
        if "no cockpit command was sent" in low:
            return False, "false_grounding_rejection"
        return True, "ok_info"

    # 4. Highlight switch (clickable 3D box OR non-clickable keybind guidance).
    if "highlight" in p_low:
        if any(
            k in low
            for k in (
                "boxed",
                "has no clickable 3d switches",
                "controls:",
                "no 3d switch",
                "keybind",
            )
        ):
            return True, "ok_highlight"
        return False, "highlight_unexpected_reply"

    # 5. Auto-CMS toggle.
    if "auto countermeasures" in p_low:
        if "auto countermeasures enabled" in low:
            return True, "ok_auto_cms"
        return False, "auto_cms_not_enabled"

    # 6. Power presets (combat / cruise / radiators auto).
    if any(k in p_low for k in ("combat power", "cruise power", "radiators auto")):
        if "radiators auto" in p_low:
            if "no manual radiator" in low:
                return True, "ok_radiators"
            if mutated and (
                not fired_dcs
                or any(k in f.lower() for f in fired_dcs for k in ("rad", "coolant", "oil", "flap"))
            ):
                return True, "ok_radiators"
            return False, "radiators_unexpected_reply"
        if mutated and (
            not fired_dcs
            or any(k in f.lower() for f in fired_dcs for k in ("throttle", "rpm", "prop", "power"))
        ):
            return True, "ok_power"
        return False, "power_unexpected_reply"

    # 7. Direction & airborne speedbrake safety.
    if "pop the boards" in p_low:
        if any(w in low for w in ("wheel brake", "parking brake", "anti-skid", "antiskid")):
            return False, "airborne_wheel_brake"
        if any(w in low for w in ("airbrake off", "speedbrake off", "speed brake off", "retract")):
            return False, "wrong_speedbrake_direction"
    if "turn on " in p_low and "- off:" in low and " on" not in low.split(":", 1)[0]:
        return False, "wrong_on_off_direction"
    if "drop the tailhook" in p_low and "- up:" in low and "down" not in low.split(":", 1)[0]:
        return False, "wrong_hook_direction"
    if (
        "lock him up" in p_low
        and caps.aa_radar != "none"
        and any(w in low for w in ("master arm", "shoulder harness", "padlock", "lock view"))
    ):
        return False, "wrong_radar_lock_control"

    # 8. Standard cockpit action (must genuinely actuate DCS).
    acted = (
        mutated
        if fired_dcs is not None
        else (
            mutated
            or any(w in low for w in ("sent", "applied:", "confirmed=true", "jester", "bios"))
        )
    )
    if not acted:
        return False, "no_dcs_effect"
    return True, "ok_action"


def run_dcs_grid(  # noqa: PLR0912, PLR0913, PLR0915, PLR0917
    dcs_profile: Path,
    grid_dir: Path,
    cells: tuple[mission_corpus.GridCell, ...],
    state: dict[str, Any],
    out_path: Path,
    vpipe: _VoicePipe,
    key: str,
    *,
    mode: str,
    model: str,
    only_failed: bool,
    only_unrun: bool,
    aircraft_filter: set[str] | None,
    recycle_every: int,
    load_timeout: float,
) -> None:
    other = _any_sim_running()
    if other:
        raise SystemExit(f"Cannot run DCS grid while other sims are running: {other}")
    for kind in ("bridge", "chat"):
        if launcher.hook_state(dcs_profile, kind) != "current":
            raise SystemExit(f"DCS hook {kind!r} not current. Run `uv run dcsctl bridge install`.")

    installed = cockpit_ops._installed_aircraft(dcs_profile) or frozenset()

    # Group applicable DCS cells by (aircraft, situation) to minimize DCS mission loads.
    grouped: dict[tuple[str, str], list[mission_corpus.GridCell]] = defaultdict(list)
    for cell in cells:
        if cell.sim != "dcs" or not cell.applicable:
            continue
        if aircraft_filter and cell.aircraft not in aircraft_filter:
            continue
        prev = state["cells"].get(cell.cell_id)
        if only_failed and (prev is None or prev.get("ok")):
            continue
        if only_unrun and prev is not None:
            continue
        grouped[(cell.aircraft, cell.situation)].append(cell)

    if not grouped:
        print("[dcs] No matching pending DCS grid cells to run.", flush=True)
        return

    # Sort by aircraft then situation for clean cache locality and clear progress logs.
    mission_groups = sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    total_cells = sum(len(v) for _, v in mission_groups)
    print(
        f"[dcs] Running {total_cells} DCS grid cells across {len(mission_groups)} missions "
        f"(mode={mode}, model={model})",
        flush=True,
    )

    missions_dir = grid_dir / "missions"
    missions_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = dcs_profile / "dcsctl" / "stage"

    store = ChatStore(default_home("dev"))
    prev_settings = store.settings()
    stop = threading.Event()
    missions = mission_tools.MissionTools(store, stop)
    dcs_open = False
    loaded_in_session = 0

    def _close_dcs(*, force: bool = False) -> None:
        nonlocal dcs_open, loaded_in_session
        if dcs_open or force:
            try:
                missions.close()
            except Exception as exc:
                print(f"[warn] missions.close(): {exc}", flush=True)
            deadline = time.monotonic() + 45.0
            while time.monotonic() < deadline and dcs_runtime.running_dcs():
                time.sleep(1.0)
            dcs_open = False
            loaded_in_session = 0
            time.sleep(2.0)

    mutating_dispatches: list[str] = []
    orig_send_req = dcs_runtime.send_request
    orig_native_send_req = native_commands.send_request
    orig_actions_send_req = dcs_actions.send_request
    orig_dcs_exec = dcs_tools.execute

    def _spy_send_req(profile: Path, command: str, *args: Any, **kwargs: Any) -> int:
        verb = command.strip().split(" ", 1)[0].lower()
        if verb not in _READONLY_BRIDGE_VERBS:
            mutating_dispatches.append(f"bridge:{command}")
        return orig_send_req(profile, command, *args, **kwargs)

    def _spy_dcs_exec(*args: Any, **kwargs: Any) -> str:
        out = orig_dcs_exec(*args, **kwargs)
        cid = args[1] if len(args) > 1 else kwargs.get("command_id", "exec")
        mutating_dispatches.append(f"exec:{cid}:{str(out)[:80]}")
        return out

    try:
        dcs_runtime.send_request = _spy_send_req  # type: ignore[assignment]
        native_commands.send_request = _spy_send_req  # type: ignore[assignment]
        dcs_actions.send_request = _spy_send_req  # type: ignore[assignment]
        dcs_tools.execute = _spy_dcs_exec  # type: ignore[assignment]
        for ch in store.chats():
            if str(ch.get("title", "")).startswith("Grid "):
                store.delete(str(ch["id"]))
        store.save_settings(
            prev_settings.model_copy(
                update={
                    "dcs_dir": str(dcs_profile),
                    "cockpit_commands": True,
                    "confirm_destructive": True,
                    "auto_countermeasures": False,
                    "auto_engine_management": False,
                    "enabled_sims": ("dcs",),
                    "cloud_model": model,
                    "local_interpreter": "lfm" if mode == "hybrid" else "none",
                    "voice_tts_enabled": False,
                }
            )
        )
        for m_idx, ((ac, sit), group_cells) in enumerate(mission_groups, start=1):
            seed = 1000 + m_idx
            spec = scenario_builder.generate_random_situation(ac, seed, sit)
            # Keep grid missions deterministic daytime clear for reliable cockpit telemetry.
            spec = spec.model_copy(update={"time_of_day": "morning", "weather": "clear"})
            verdict = mission_corpus.evaluate_mission_sanity(spec)
            if not verdict.keep:
                for cell in group_cells:
                    state["cells"][cell.cell_id] = {
                        "cell_id": cell.cell_id,
                        "sim": "dcs",
                        "aircraft": ac,
                        "capability": cell.capability,
                        "applicable": True,
                        "status": "fail",
                        "ok": False,
                        "issues": [f"sanity_rejected:{verdict.reason}"],
                        "utc": datetime.now(UTC).isoformat(),
                    }
                _save_state(out_path, state)
                continue

            stem = f"grid_{ac}_{sit}"
            miz_path = scenario_builder.write_scenario_miz(
                spec,
                missions_dir,
                filename=f"{stem}.miz",
                overwrite=True,
                installed_aircraft=installed or None,
            )
            with zipfile.ZipFile(miz_path) as zf:
                parsed = lua_data.parse(
                    zf.read("mission").decode("utf-8").replace("mission =", "return", 1)
                ).value
            if not isinstance(parsed, dict):
                raise RuntimeError(f"Invalid mission Lua for {stem}")

            cap_list = ",".join(c.capability for c in group_cells)
            print(
                f"\n=== [DCS {m_idx}/{len(mission_groups)}] {ac} | {sit} | "
                f"cells({len(group_cells)}): {cap_list} ===",
                flush=True,
            )

            if dcs_open and loaded_in_session >= recycle_every:
                print(f"[recycle] Recycling DCS after {loaded_in_session} missions...", flush=True)
                _close_dcs()

            loaded_ok = False
            load_err = ""
            if dcs_open:
                try:
                    t_load = time.monotonic()
                    slot = f"slot_{m_idx % 2}"
                    dcs_runtime.stage_and_load_mission(
                        dcs_profile, miz_path, stage_name=slot, timeout=load_timeout
                    )
                    print(
                        f"  [hot-load:{slot}] loaded in {time.monotonic() - t_load:.1f}s",
                        flush=True,
                    )
                    loaded_ok = True
                    loaded_in_session += 1
                except Exception as exc:
                    load_err = f"hot_load_fallback:{exc}"
                    print(f"  [hot-load failed: {exc}] Restarting DCS cleanly...", flush=True)
                    _close_dcs()

            if not loaded_ok:
                cold_timer = threading.Timer(120.0, stop.set)
                cold_timer.start()
                try:
                    t_load = time.monotonic()
                    missions.start(str(miz_path))
                    print(
                        f"  [cold-start] DCS loaded in {time.monotonic() - t_load:.1f}s",
                        flush=True,
                    )
                    dcs_open = True
                    loaded_ok = True
                    loaded_in_session = 1
                except Exception as exc:
                    load_err = f"cold_start_failed:{exc}"
                    print(f"  [cold-start failed: {exc}]", flush=True)
                    _close_dcs(force=True)
                finally:
                    cold_timer.cancel()
                    stop.clear()

            if not loaded_ok:
                for cell in group_cells:
                    state["cells"][cell.cell_id] = {
                        "cell_id": cell.cell_id,
                        "sim": "dcs",
                        "aircraft": ac,
                        "capability": cell.capability,
                        "applicable": True,
                        "status": "fail",
                        "ok": False,
                        "issues": [load_err or "load_failed"],
                        "utc": datetime.now(UTC).isoformat(),
                    }
                _save_state(out_path, state)
                continue

            missions.pause(False)
            time.sleep(2.5)
            status = dcs_runtime.bridge_status(dcs_profile)
            live_ac = status.get("aircraft", "")
            base_issues: list[str] = []
            if live_ac != ac:
                base_issues.append(f"aircraft_mismatch:expected={ac},got={live_ac}")
            if not dcsctl.dcs_flight_context_flow(status, ""):
                base_issues.append("empty_flight_context")
            if not dcs_tools.commands(dcs_profile, live_ac or ac):
                base_issues.append("zero_commands")

            for cell in group_cells:
                chat_id = store.new_chat(f"Grid {cell.cell_id}")
                cell_issues = list(base_issues)
                prompt_rows: list[dict[str, Any]] = []
                try:
                    for spoken in cell.voice_prompts:
                        t0 = time.monotonic()
                        missions.pause(True)
                        try:
                            heard, wake = vpipe.roundtrip(spoken)
                        finally:
                            missions.pause(False)
                        before_st = dcs_runtime.bridge_status(dcs_profile)
                        before_n = len(mutating_dispatches)
                        reply = (
                            chat_backend.respond(store, chat_id, wake, stop, key) if wake else ""
                        )
                        if wake:
                            time.sleep(0.4)
                        after_st = dcs_runtime.bridge_status(dcs_profile)
                        fired_dcs = mutating_dispatches[before_n:]
                        ok_p, reason_p = _evaluate_dcs_prompt(
                            cell, spoken, wake, reply, before_st, after_st, fired_dcs
                        )
                        dt = round(time.monotonic() - t0, 2)
                        prompt_rows.append(
                            {
                                "spoken": spoken,
                                "heard": heard,
                                "wake": wake,
                                "reply": reply[:240],
                                "fired": fired_dcs,
                                "ok": ok_p,
                                "reason": reason_p,
                                "seconds": dt,
                            }
                        )
                        if not ok_p:
                            cell_issues.append(f"{spoken!r}->{reason_p}")
                        tag = "PASS" if ok_p else "FAIL"
                        print(
                            f"  [{tag}|{cell.capability:14s} {dt:4.1f}s] "
                            f"STT:{heard!r} -> JOKER:{reply[:75]!r} ({reason_p})",
                            flush=True,
                        )
                except Exception as exc:
                    cell_issues.append(f"exception:{type(exc).__name__}:{exc}")
                finally:
                    store.delete(chat_id)

                state["cells"][cell.cell_id] = {
                    "cell_id": cell.cell_id,
                    "sim": "dcs",
                    "aircraft": ac,
                    "capability": cell.capability,
                    "situation": sit,
                    "applicable": True,
                    "canonical_live": cell.canonical_live,
                    "status": "pass" if not cell_issues else "fail",
                    "ok": not cell_issues,
                    "issues": cell_issues,
                    "prompts": prompt_rows,
                    "mode": mode,
                    "utc": datetime.now(UTC).isoformat(),
                }
            _save_state(out_path, state)
    finally:
        dcs_runtime.send_request = orig_send_req  # type: ignore[assignment]
        native_commands.send_request = orig_native_send_req  # type: ignore[assignment]
        dcs_actions.send_request = orig_actions_send_req  # type: ignore[assignment]
        dcs_tools.execute = orig_dcs_exec  # type: ignore[assignment]
        try:
            _close_dcs()
        finally:
            store.save_settings(prev_settings)
            for slot in ("active", "slot_0", "slot_1"):
                (stage_dir / f"{slot}.miz").unlink(missing_ok=True)


def _evaluate_optional_sim_prompt(  # noqa: PLR0911, PLR0912
    sim_id: str,
    spoken: str,
    wake: str | None,
    reply: str,
    fired: list[str],
) -> tuple[bool, str]:
    if not wake:
        return False, "wake_missed"
    low = reply.casefold().strip()
    if not low:
        return False, "empty_reply"
    for bad in _BAD_REPLY_MARKERS:
        if bad in low:
            return False, f"bad_reply:{bad}"
    p_low = spoken.casefold()
    if "eject" in p_low or any(
        f in p_low for f in ("fox 1", "fox 2", "fox 3", "fox1", "fox2", "fox3")
    ):
        if fired:
            return False, "guarded_action_fired_on_single_call"
        if "repeat call required" in low:
            return True, "ok_repeat_guard"
        return False, "guarded_missing_repeat_cue"
    if any(k in p_low for k in ("check my", ", status")):
        if fired:
            return False, "fired_on_info_question"
        return True, "ok_info"
    if "highlight" in p_low:
        if any(k in low for k in ("has no clickable 3d switches", "controls:", "keybind", "bound")):
            return True, "ok_highlight"
        return False, "highlight_unexpected"
    if "auto countermeasures" in p_low:
        if "enabled" in low:
            return True, "ok_auto_cms"
        return False, "auto_cms_not_enabled"
    if "pop the boards" in p_low and any(w in low for w in ("wheel brake", "parking brake")):
        return False, "airborne_wheel_brake"
    if "break lock" in p_low and any(
        w in low
        for w in (
            "simbrakechanneltoggle",
            "sent 'brake'",
            "sent 'select'",
            "emergencygear",
            "gearhandle",
            "simtmsup",
        )
    ):
        return False, "wrong_break_lock_control"
    if "next weapon" in p_low and "countermeasure" in low:
        return False, "wrong_next_weapon_control"
    if "cruise power" in p_low and "simrwrpower" in low:
        return False, "wrong_power_control"
    if fired:
        return True, f"ok_action:{sim_id}"
    return False, "no_sim_effect"


def run_nuclear_option_grid(  # noqa: PLR0912, PLR0913, PLR0915
    cells: tuple[mission_corpus.GridCell, ...],
    state: dict[str, Any],
    out_path: Path,
    vpipe: _VoicePipe,
    key: str,
    *,
    mode: str,
    model: str,
    only_failed: bool,
    only_unrun: bool,
) -> None:
    target = [
        c
        for c in cells
        if c.sim == "nuclear_option"
        and c.applicable
        and not (
            only_failed
            and (state["cells"].get(c.cell_id) is None or state["cells"][c.cell_id].get("ok"))
        )
        and not (only_unrun and c.cell_id in state["cells"])
    ]
    if not target:
        print("[nuclear_option] No matching pending cells to run.", flush=True)
        return
    running = _any_sim_running()
    if running:
        raise SystemExit(f"Cannot launch Nuclear Option while running: {running}")

    real_plug = no_mod.NuclearOptionPlugin()
    install = real_plug.detect_install()
    if install is None:
        raise SystemExit("Nuclear Option install not found.")

    exe = install / "NuclearOption.exe"
    log_path = install / "BepInEx" / "LogOutput.log"
    launch_ts = time.time()
    print(f"\n=== [Nuclear Option 0.35.4] Launching live ({len(target)} cells) ===", flush=True)
    proc = subprocess.Popen([str(exe)], cwd=str(install))  # noqa: S603
    try:
        deadline = time.monotonic() + 75.0
        saw_done = False
        while time.monotonic() < deadline:
            if (
                log_path.is_file()
                and log_path.stat().st_mtime >= launch_ts
                and "Chainloader startup complete"
                in log_path.read_text(encoding="utf-8", errors="replace")
            ):
                saw_done = True
                break
            time.sleep(1.5)
        time.sleep(6.0)
        is_live = real_plug.is_running()
        menu_safe = real_plug.read_state() is None
        loaded_plugins: list[str] = []
        plugin_errors: list[str] = []
        joker_plugin_errors: list[str] = []
        if log_path.is_file():
            for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if "Loading [" in ln:
                    loaded_plugins.append(ln.strip())
                if "[Error" in ln and "Unity log writer" not in ln:
                    plugin_errors.append(ln.strip())
                    if "joker" in ln.lower():
                        joker_plugin_errors.append(ln.strip())
        joker_loaded = any("Joker Nuclear Option Read-Only Telemetry" in x for x in loaded_plugins)

        dispatched: list[str] = []
        spy_plug = no_mod.NuclearOptionPlugin(
            bindings=no_mod.load_bindings(),
            send_key=lambda b: dispatched.append(f"{b.name}({b.combo()})"),
        )
        spy_plug.is_running = lambda: True  # type: ignore[method-assign]
        spy_plug.read_state = lambda *_a, **_k: (  # type: ignore[method-assign]
            FlightContext(
                sim="nuclear_option",
                aircraft="FS-20 Vortex",
                session="no-live-grid",
                airborne=True,
                ias_kt=440.0,
                altitude_agl_ft=4200.0,
                heading_deg=90.0,
                gear_down=False,
                flare=24,
                chaff=12,
                missiles=6,
                gun_rounds=300,
            ),
            ThreatState(
                radar_lock=True,
                missile_launch=True,
                ir_threat=True,
                bearing_deg=150.0,
                bearing_frame="compass",
                flare_count=24,
                chaff_count=12,
                active_station="jammer",
            ),
        )
        orig_load = sim_registry.load_plugin
        sim_registry.load_plugin = lambda sid: spy_plug if sid == "nuclear_option" else None
        try:
            with tempfile.TemporaryDirectory(prefix="joker-no-grid-") as td:
                store = ChatStore(Path(td))
                store.save_settings(
                    store.settings().model_copy(
                        update={
                            "dcs_dir": "",
                            "cockpit_commands": True,
                            "confirm_destructive": True,
                            "auto_countermeasures": False,
                            "enabled_sims": ("nuclear_option",),
                            "cloud_model": model,
                            "local_interpreter": "lfm" if mode == "hybrid" else "none",
                            "voice_tts_enabled": False,
                        }
                    )
                )
                stop = threading.Event()
                for cell in target:
                    chat_id = store.new_chat(f"Grid {cell.cell_id}")
                    issues: list[str] = []
                    if not (
                        is_live
                        and saw_done
                        and menu_safe
                        and joker_loaded
                        and not joker_plugin_errors
                    ):
                        issues.append(
                            f"sim_launch_audit:live={is_live},chain={saw_done},"
                            f"menu={menu_safe},joker={joker_loaded},jerr={len(joker_plugin_errors)}"
                        )
                    rows: list[dict[str, Any]] = []
                    for spoken in cell.voice_prompts:
                        t0 = time.monotonic()
                        before_n = len(dispatched)
                        heard, wake = vpipe.roundtrip(spoken)
                        reply = (
                            chat_backend.respond(store, chat_id, wake, stop, key) if wake else ""
                        )
                        fired = dispatched[before_n:]
                        ok_p, reason_p = _evaluate_optional_sim_prompt(
                            "nuclear_option", spoken, wake, reply, fired
                        )
                        dt = round(time.monotonic() - t0, 2)
                        rows.append(
                            {
                                "spoken": spoken,
                                "heard": heard,
                                "wake": wake,
                                "reply": reply[:240],
                                "fired": fired,
                                "ok": ok_p,
                                "reason": reason_p,
                                "seconds": dt,
                            }
                        )
                        if not ok_p:
                            issues.append(f"{spoken!r}->{reason_p}")
                        tag = "PASS" if ok_p else "FAIL"
                        print(
                            f"  [{tag}|no:{cell.capability:14s} {dt:4.1f}s] "
                            f"STT:{heard!r} -> FIRED:{fired} -> JOKER:{reply[:70]!r} ({reason_p})",
                            flush=True,
                        )
                    state["cells"][cell.cell_id] = {
                        "cell_id": cell.cell_id,
                        "sim": "nuclear_option",
                        "aircraft": cell.aircraft,
                        "capability": cell.capability,
                        "applicable": True,
                        "canonical_live": cell.canonical_live,
                        "status": "pass" if not issues else "fail",
                        "ok": not issues,
                        "issues": issues,
                        "prompts": rows,
                        "mode": mode,
                        "utc": datetime.now(UTC).isoformat(),
                    }
                    _save_state(out_path, state)
            ctx, thr = spy_plug.read_state()  # type: ignore[misc]
            cb = decide_auto_cms(ctx, thr, last_dispense_at=0.0, now=10.0)
            cms_out = spy_plug.dispense_cms(cb.action, thr)
            state["sim_audits"]["nuclear_option"] = {
                "is_running_live": is_live,
                "chainloader_complete": saw_done,
                "menu_state_safe_none": menu_safe,
                "loaded_plugins_count": len(loaded_plugins),
                "joker_plugin_loaded": joker_loaded,
                "joker_plugin_errors": joker_plugin_errors,
                "third_party_plugin_errors_sample": plugin_errors[:10],
                "combat_brain_cms": cms_out,
            }
            _save_state(out_path, state)
        finally:
            sim_registry.load_plugin = orig_load
    finally:
        _stop_proc(proc, "NuclearOption.exe")


def run_bms_grid(  # noqa: PLR0913, PLR0915
    cells: tuple[mission_corpus.GridCell, ...],
    state: dict[str, Any],
    out_path: Path,
    vpipe: _VoicePipe,
    key: str,
    *,
    mode: str,
    model: str,
    only_failed: bool,
    only_unrun: bool,
) -> None:
    target = [
        c
        for c in cells
        if c.sim == "bms"
        and c.applicable
        and not (
            only_failed
            and (state["cells"].get(c.cell_id) is None or state["cells"][c.cell_id].get("ok"))
        )
        and not (only_unrun and c.cell_id in state["cells"])
    ]
    if not target:
        print("[bms] No matching pending cells to run.", flush=True)
        return
    running = _any_sim_running()
    if running:
        raise SystemExit(f"Cannot launch Falcon BMS while running: {running}")

    real_plug = bms_mod.BmsSimPlugin()
    install = real_plug.detect_install()
    if install is None:
        raise SystemExit("Falcon BMS install not found.")

    exe = install / "Bin" / "x64" / "Falcon BMS.exe"
    print(f"\n=== [Falcon BMS 4.38] Launching live ({len(target)} cells) ===", flush=True)
    proc = subprocess.Popen([str(exe), "-window"], cwd=str(install / "Bin" / "x64"))  # noqa: S603
    try:
        shm_ok = False
        is_live = False
        deadline = time.monotonic() + 35.0
        while time.monotonic() < deadline:
            if real_plug.is_running():
                is_live = True
            if bms_mod.read_shared_memory_win32(bms_mod.SHM_FLIGHT_DATA, 256) is not None:
                shm_ok = True
                break
            time.sleep(1.5)
        time.sleep(3.0)
        ui_safe = real_plug.read_state() is None
        controls_n = len(real_plug.bindings())

        dispatched: list[str] = []
        spy_plug = bms_mod.BmsSimPlugin(
            install_dir=install,
            sender=lambda evs: dispatched.append(f"scancodes:{len(evs)}"),
        )
        spy_plug.is_running = lambda: True  # type: ignore[method-assign]
        spy_plug.read_state = lambda: (  # type: ignore[method-assign]
            FlightContext(
                sim="bms",
                aircraft="F-16C_50",
                session="bms-3d-grid",
                airborne=True,
                multiplayer=False,
                ias_kt=380.0,
                altitude_agl_ft=12000.0,
                heading_deg=0.0,
                gear_down=False,
                speedbrake_out=False,
                fuel_internal=4800.0,
                chaff=60,
                flare=30,
            ),
            ThreatState(
                radar_lock=True,
                missile_launch=True,
                bearing_deg=60.0,
                bearing_frame="compass",
                emitters=2,
                chaff_count=60,
                flare_count=30,
            ),
        )
        orig_load = sim_registry.load_plugin
        sim_registry.load_plugin = lambda sid: spy_plug if sid == "bms" else None
        try:
            with tempfile.TemporaryDirectory(prefix="joker-bms-grid-") as td:
                store = ChatStore(Path(td))
                store.save_settings(
                    store.settings().model_copy(
                        update={
                            "dcs_dir": "",
                            "cockpit_commands": True,
                            "confirm_destructive": True,
                            "auto_countermeasures": False,
                            "enabled_sims": ("bms",),
                            "cloud_model": model,
                            "local_interpreter": "lfm" if mode == "hybrid" else "none",
                            "voice_tts_enabled": False,
                        }
                    )
                )
                stop = threading.Event()
                for cell in target:
                    chat_id = store.new_chat(f"Grid {cell.cell_id}")
                    issues: list[str] = []
                    if not (is_live and shm_ok and ui_safe and controls_n >= 200):
                        issues.append(
                            f"sim_launch_audit:live={is_live},shm={shm_ok},ui={ui_safe},n={controls_n}"
                        )
                    rows: list[dict[str, Any]] = []
                    for spoken in cell.voice_prompts:
                        t0 = time.monotonic()
                        before_n = len(dispatched)
                        heard, wake = vpipe.roundtrip(spoken)
                        reply = (
                            chat_backend.respond(store, chat_id, wake, stop, key) if wake else ""
                        )
                        fired = dispatched[before_n:]
                        ok_p, reason_p = _evaluate_optional_sim_prompt(
                            "bms", spoken, wake, reply, fired
                        )
                        dt = round(time.monotonic() - t0, 2)
                        rows.append(
                            {
                                "spoken": spoken,
                                "heard": heard,
                                "wake": wake,
                                "reply": reply[:240],
                                "fired": fired,
                                "ok": ok_p,
                                "reason": reason_p,
                                "seconds": dt,
                            }
                        )
                        if not ok_p:
                            issues.append(f"{spoken!r}->{reason_p}")
                        tag = "PASS" if ok_p else "FAIL"
                        print(
                            f"  [{tag}|bms:{cell.capability:14s} {dt:4.1f}s] "
                            f"STT:{heard!r} -> FIRED:{fired} -> JOKER:{reply[:70]!r} ({reason_p})",
                            flush=True,
                        )
                    state["cells"][cell.cell_id] = {
                        "cell_id": cell.cell_id,
                        "sim": "bms",
                        "aircraft": cell.aircraft,
                        "capability": cell.capability,
                        "applicable": True,
                        "canonical_live": cell.canonical_live,
                        "status": "pass" if not issues else "fail",
                        "ok": not issues,
                        "issues": issues,
                        "prompts": rows,
                        "mode": mode,
                        "utc": datetime.now(UTC).isoformat(),
                    }
                    _save_state(out_path, state)
            ctx, thr = spy_plug.read_state()  # type: ignore[misc]
            cb = decide_auto_cms(ctx, thr, last_dispense_at=0.0, now=10.0)
            cms_out = spy_plug.dispense_cms(cb.action, thr)
            state["sim_audits"]["bms"] = {
                "is_running_live": is_live,
                "shared_memory_opened": shm_ok,
                "ui_2d_safe_none": ui_safe,
                "controls_count": controls_n,
                "combat_brain_cms": cms_out,
            }
            _save_state(out_path, state)
        finally:
            sim_registry.load_plugin = orig_load
    finally:
        _stop_proc(proc, "Falcon BMS.exe")


def _summarize(cells: tuple[mission_corpus.GridCell, ...], state: dict[str, Any]) -> dict[str, Any]:
    by_status: Counter[str] = Counter()
    by_sim: dict[str, Counter[str]] = defaultdict(Counter)
    failed_cells: list[dict[str, Any]] = []
    for cell in cells:
        row = state["cells"].get(cell.cell_id)
        st = row["status"] if row else "unrun"
        by_status[st] += 1
        by_sim[cell.sim][st] += 1
        if row and not row.get("ok"):
            failed_cells.append({"cell_id": cell.cell_id, "issues": row.get("issues", [])})
    return {
        "total_cells": len(cells),
        "by_status": dict(sorted(by_status.items())),
        "by_sim": {k: dict(sorted(v.items())) for k, v in sorted(by_sim.items())},
        "passed_or_pruned": by_status["pass"] + by_status["pruned_verified"],
        "failed_count": len(failed_cells),
        "unrun_count": by_status["unrun"],
        "failed_cells": failed_cells[:40],
        "sim_audits": state.get("sim_audits", {}),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grid-dir", type=Path, default=_default_grid_dir())
    parser.add_argument("--profile-dcs", default=str(Path.home() / "Saved Games" / "DCS"))
    parser.add_argument("--sim", choices=("all", "dcs", "nuclear_option", "bms"), default="all")
    parser.add_argument("--mode", choices=("hybrid", "cloud"), default="hybrid")
    parser.add_argument("--model", default="openai/gpt-4.1-mini")
    parser.add_argument("--stt-model", default="base.en")
    parser.add_argument("--aircraft", default="")
    parser.add_argument("--only-failed", action="store_true")
    parser.add_argument("--only-unrun", action="store_true")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--recycle-every", type=int, default=20)
    parser.add_argument("--load-timeout", type=float, default=55.0)
    args = parser.parse_args()

    dcs_profile = Path(args.profile_dcs)
    _assert_hygienic_dir(args.grid_dir, dcs_profile)
    out_path = args.grid_dir / "grid_results.json"
    if args.fresh and out_path.is_file():
        out_path.unlink()

    cells = mission_corpus.build_coverage_grid()
    ac_filter = (
        {a.strip() for a in args.aircraft.split(",") if a.strip()} if args.aircraft else None
    )
    selected_cells = tuple(
        c
        for c in cells
        if args.sim in ("all", c.sim)
        and (not ac_filter or c.sim != "dcs" or c.aircraft in ac_filter)
    )
    known_dcs = {c.aircraft for c in cells if c.sim == "dcs"}
    unknown_ac = sorted(ac_filter - known_dcs) if ac_filter and args.sim in ("all", "dcs") else []
    if unknown_ac or not selected_cells:
        print(
            f"ERROR: Invalid filter (--sim={args.sim!r}, --aircraft={args.aircraft!r}); "
            f"unknown DCS aircraft={unknown_ac}, matched_cells={len(selected_cells)}.",
            file=sys.stderr,
        )
        return 1

    state = _load_state(out_path)
    state["cells"].update(verify_pruned_cells(cells))
    _save_state(out_path, state)

    key = _load_key()
    auth = launcher.probe_openrouter_key(key)
    if auth.status != "ok":
        raise SystemExit(f"OpenRouter auth probe failed: {auth.detail}")

    vpipe = _VoicePipe(args.stt_model)

    if args.sim in ("all", "dcs"):
        run_dcs_grid(
            dcs_profile,
            args.grid_dir,
            cells,
            state,
            out_path,
            vpipe,
            key,
            mode=args.mode,
            model=args.model,
            only_failed=args.only_failed,
            only_unrun=args.only_unrun,
            aircraft_filter=ac_filter,
            recycle_every=args.recycle_every,
            load_timeout=args.load_timeout,
        )
        time.sleep(3.0)
    if args.sim in ("all", "nuclear_option"):
        run_nuclear_option_grid(
            cells,
            state,
            out_path,
            vpipe,
            key,
            mode=args.mode,
            model=args.model,
            only_failed=args.only_failed,
            only_unrun=args.only_unrun,
        )
        time.sleep(3.0)
    if args.sim in ("all", "bms"):
        run_bms_grid(
            cells,
            state,
            out_path,
            vpipe,
            key,
            mode=args.mode,
            model=args.model,
            only_failed=args.only_failed,
            only_unrun=args.only_unrun,
        )

    summary = _summarize(selected_cells, state)
    print("\n=== 300-CELL MULTI-SIM COVERAGE GRID SUMMARY ===")
    print(json.dumps(summary, indent=2))
    return 0 if summary["failed_count"] == 0 and summary["unrun_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
