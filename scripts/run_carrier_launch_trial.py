# SPDX-License-Identifier: GPL-3.0-or-later
"""Live DCS World carrier cold-deck prep and catapult/ski-jump launch trial.

Exercises all 6 installed carrier-capable DCS aircraft end-to-end through the real
Kokoro-82M TTS -> Faster-Whisper STT -> Wake Flow -> Option B Hybrid -> live DCS World
bridge pipeline:
  - FA-18C_hornet, F-14B, F-14A-135-GR, F-14BU, A-4E-C on CVN-74 Stennis (catapult + salute)
  - Su-33 on Admiral Kuznetsov (ski-jump launch)

Verifies:
  1. Moving-carrier body-frame relative telemetry (`flight.carrier.*`) on deck.
  2. Cold-deck spawn prep (`carrier_deck`, `start_mode="cold"`).
  3. Live hot-on-catapult / ski-jump launch (`carrier_deck`, `start_mode="runway"`),
     real catapult/ski-jump acceleration, positive climb liftoff, gear cleanup, and
     live DCS screenshot capture.

All generated .miz files and artifacts live strictly under
`%LOCALAPPDATA%\\dcsctl\\carrier_launch_trial` (never inside `Saved Games\\DCS\\Missions`).
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dcsctl
from dcsctl.adapters import (  # noqa: TID251
    actions as dcs_actions,
)
from dcsctl.adapters import (  # noqa: TID251
    chat_backend,
    credentials,
    dcs_paths,
    dcs_runtime,
    dcs_tools,
    launcher,
    mission_tools,
    native_commands,
    tts,
    voice,
)
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.core import scenario_builder
from dcsctl.core.voice import SAMPLE_RATE_HZ

ALL_CARRIER_JETS: tuple[str, ...] = (
    "FA-18C_hornet",
    "F-14B",
    "F-14A-135-GR",
    "F-14BU",
    "A-4E-C",
    "Su-33",
)

COLD_DECK_JETS: tuple[str, ...] = (
    "FA-18C_hornet",
    "F-14B",
    "A-4E-C",
    "Su-33",
)

# Natural-language pilot voice calls per aircraft family (zero hardcoded actuator IDs).
# In DCS `From Runway` on CVN-74 Stennis, aircraft spawn lined up and hooked into Catapult 1
# (pressing Catapult Hook-Up `U` again toggles them OFF the shuttle); hook-up voice commands are
# exercised in Stage A cold-deck prep, while Stage B runs throttle run-up -> salute -> real launch.
LAUNCH_VOICE_CALLS: dict[str, tuple[tuple[str, float], ...]] = {
    "FA-18C_hornet": (
        ("Hey Joker, flaps half", 1.0),
        ("Hey Joker, combat power", 4.5),
        ("Hey Joker, salute the shooter", 0.5),
    ),
    "F-14B": (
        ("Hey Joker, combat power", 4.5),
        ("Hey Joker, salute the shooter", 0.5),
    ),
    "F-14A-135-GR": (
        ("Hey Joker, combat power", 4.5),
        ("Hey Joker, salute the shooter", 0.5),
    ),
    "F-14BU": (
        ("Hey Joker, combat power", 4.5),
        ("Hey Joker, salute the shooter", 0.5),
    ),
    "A-4E-C": (
        ("Hey Joker, flaps down", 2.0),
        ("Hey Joker, combat power", 4.5),
        ("Hey Joker, salute the shooter", 0.0),
    ),
    "Su-33": (
        ("Hey Joker, flaps down", 1.0),
        ("Hey Joker, combat power", 3.5),
        ("Hey Joker, special afterburner", 0.5),
    ),
}

COLD_PREP_CALLS: dict[str, tuple[str, ...]] = {
    "FA-18C_hornet": (
        "Hey Joker, walk me through carrier launch",
        "Hey Joker, hook up to the catapult",
        "Hey Joker, turn on navigation lights",
    ),
    "F-14B": (
        "Hey Joker, walk me through carrier launch",
        "Hey Joker, hook up to the catapult",
        "Hey Joker, turn on navigation lights",
    ),
    "A-4E-C": (
        "Hey Joker, walk me through carrier launch",
        "Hey Joker, hook up to the catapult",
        "Hey Joker, turn on navigation lights",
    ),
    "Su-33": (
        "Hey Joker, walk me through carrier launch",
        "Hey Joker, unfold wings",
        "Hey Joker, turn on navigation lights",
    ),
}

_READONLY_BRIDGE_VERBS = frozenset({"tactical", "catalog", "pause", "unpause", "shot"})


class _VoicePipe:
    """Kokoro-82M TTS -> 16 kHz PCM16 -> Faster-Whisper STT voice roundtrip."""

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


def _assert_hygienic_dir(out_dir: Path, dcs_profile: Path) -> None:
    resolved = out_dir.resolve()
    parts_low = [p.casefold() for p in resolved.parts]
    if "saved games" in parts_low and "missions" in parts_low:
        raise SystemExit(f"Refusing artifacts inside Saved Games\\...\\Missions: {resolved}")
    if resolved.is_relative_to((dcs_profile / "Missions").resolve()):
        raise SystemExit(f"Refusing artifacts inside DCS profile Missions dir: {resolved}")


def _f(st: dict[str, str], key: str) -> float | None:
    raw = st.get(key, "")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _extract_telemetry(st: dict[str, str]) -> dict[str, Any]:
    return {
        "aircraft": st.get("aircraft", ""),
        "paused": st.get("paused") == "true",
        "model_time": _f(st, "model_time"),
        "ias_mps": _f(st, "flight.ias_mps"),
        "tas_mps": _f(st, "flight.tas_mps"),
        "agl_m": _f(st, "flight.altitude_agl_m"),
        "msl_m": _f(st, "flight.altitude_msl_m"),
        "vsi_mps": _f(st, "flight.vertical_speed_mps"),
        "rpm_l": _f(st, "flight.engine.RPM.left"),
        "rpm_r": _f(st, "flight.engine.RPM.right"),
        "gear": _f(st, "flight.mechanical.gear.value"),
        "flaps": _f(st, "flight.mechanical.flaps.value"),
        "carrier": {
            "name": st.get("flight.carrier.name", ""),
            "type": st.get("flight.carrier.type", ""),
            "distance_m": _f(st, "flight.carrier.distance_m"),
            "rel_fwd_m": _f(st, "flight.carrier.rel_fwd_m"),
            "rel_right_m": _f(st, "flight.carrier.rel_right_m"),
            "rel_alt_m": _f(st, "flight.carrier.rel_alt_m"),
            "heading_deg": _f(st, "flight.carrier.heading_deg"),
            "speed_mps": _f(st, "flight.carrier.speed_mps"),
        },
        "last": st.get("last", ""),
    }


def _load_key() -> str:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return env_key or credentials.load(default_home("prod"))


def main() -> None:  # noqa: PLR0912, PLR0915
    parser = argparse.ArgumentParser(
        description="Live DCS carrier cold-deck & catapult launch trial"
    )
    parser.add_argument(
        "--aircraft",
        default=",".join(ALL_CARRIER_JETS),
        help="Comma-separated carrier jets to run",
    )
    parser.add_argument(
        "--skip-cold",
        action="store_true",
        help="Skip Stage A cold-deck telemetry/prep checks",
    )
    parser.add_argument(
        "--mode",
        choices=("hybrid", "cloud"),
        default="hybrid",
        help="Router mode (default: hybrid Option B)",
    )
    parser.add_argument(
        "--model",
        default="anthropic/claude-sonnet-4.6",
        help="Cloud fallback model",
    )
    parser.add_argument(
        "--watch-seconds",
        type=float,
        default=22.0,
        help="Seconds to observe catapult/ski-jump acceleration and climb",
    )
    args = parser.parse_args()

    jets = tuple(a.strip() for a in args.aircraft.split(",") if a.strip())
    if not jets:
        raise SystemExit("No aircraft selected; pass non-empty --aircraft values.")
    unknown_jets = [ac for ac in jets if ac not in LAUNCH_VOICE_CALLS]
    if unknown_jets:
        raise SystemExit(
            f"Unsupported carrier aircraft: {unknown_jets}. "
            f"Choose from: {', '.join(ALL_CARRIER_JETS)}"
        )
    key = _load_key()
    if not key:
        raise SystemExit("OPENROUTER_API_KEY missing.")

    prod_store = ChatStore(default_home("prod"))
    dcs_profile = launcher.resolve_profile(None, prod_store.settings().dcs_dir)
    if not (dcs_profile / "Scripts").is_dir():
        raise SystemExit(f"DCS profile Scripts dir not found: {dcs_profile}")
    for kind in ("bridge", "chat"):
        state = launcher.hook_state(dcs_profile, kind)
        if state != "current":
            raise SystemExit(f"DCS {kind} hook is {state}; install current hooks first.")
    # Isolate all live trial settings/chats in the `dev` profile so `prod` is never mutated.
    store = ChatStore(default_home("dev"))
    prev_settings = store.settings()

    out_dir = dcs_paths.local_data_dir("carrier_launch_trial")
    _assert_hygienic_dir(out_dir, dcs_profile)
    missions_dir = out_dir / "missions"
    missions_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.json"

    if dcs_runtime.running_dcs():
        raise SystemExit("Close any running DCS instance before starting the carrier trial.")

    vpipe = _VoicePipe()
    stop = threading.Event()
    missions = mission_tools.MissionTools(store, stop)
    dcs_open = False
    slot_idx = 0

    def _close_dcs(*, force: bool = False) -> None:
        nonlocal dcs_open
        if dcs_open or force:
            try:
                missions.close()
            except Exception as exc:
                print(f"[warn] missions.close(): {exc}", flush=True)
            deadline = time.monotonic() + 45.0
            while time.monotonic() < deadline and dcs_runtime.running_dcs():
                time.sleep(1.0)
            dcs_open = False
            time.sleep(2.0)

    def _load_miz(miz_path: Path) -> None:
        nonlocal dcs_open, slot_idx
        if dcs_open:
            try:
                slot = f"carrier_{slot_idx % 2}"
                slot_idx += 1
                t0 = time.monotonic()
                dcs_runtime.stage_and_load_mission(
                    dcs_profile, miz_path, stage_name=slot, timeout=90.0
                )
                print(f"  [hot-load:{slot}] loaded in {time.monotonic() - t0:.1f}s", flush=True)
                return
            except Exception as exc:
                print(f"  [hot-load failed: {exc}] Restarting DCS cleanly...", flush=True)
                _close_dcs()
        cold_timer = threading.Timer(120.0, stop.set)
        cold_timer.start()
        try:
            t0 = time.monotonic()
            missions.start(str(miz_path))
            print(f"  [cold-start] DCS loaded in {time.monotonic() - t0:.1f}s", flush=True)
            dcs_open = True
        finally:
            cold_timer.cancel()
            stop.clear()

    mutating_dispatches: list[str] = []
    orig_send_req = dcs_runtime.send_request
    orig_native_send_req = native_commands.send_request
    orig_actions_send_req = dcs_actions.send_request
    orig_dcs_exec = dcs_tools.execute

    def _spy_send_req(profile: Path, command: str, *a: Any, **kw: Any) -> int:
        verb = command.strip().split(" ", 1)[0].lower()
        if verb not in _READONLY_BRIDGE_VERBS:
            mutating_dispatches.append(f"bridge:{command}")
        return orig_send_req(profile, command, *a, **kw)

    def _spy_dcs_exec(*a: Any, **kw: Any) -> str:
        out = orig_dcs_exec(*a, **kw)
        cid = a[1] if len(a) > 1 else kw.get("command_id", "exec")
        mutating_dispatches.append(f"exec:{cid}")
        return out

    def _speak_and_send(chat_id: str, spoken: str, pause_for_stt: bool = True) -> dict[str, Any]:
        t0 = time.monotonic()
        if pause_for_stt:
            missions.pause(True)
        try:
            heard, wake = vpipe.roundtrip(spoken)
        finally:
            if pause_for_stt:
                missions.pause(False)
        before_n = len(mutating_dispatches)
        reply = chat_backend.respond(store, chat_id, wake, stop, key) if wake else ""
        time.sleep(0.4)
        fired = mutating_dispatches[before_n:]
        dt = round(time.monotonic() - t0, 2)
        print(
            f"  [VOICE {dt:4.1f}s] {spoken!r} -> STT:{heard!r} -> "
            f"JOKER:{reply[:85]!r} fired={fired}",
            flush=True,
        )
        return {
            "spoken": spoken,
            "heard": heard,
            "wake": wake,
            "reply": reply,
            "fired": fired,
            "seconds": dt,
        }

    report: dict[str, Any] = {
        "started_utc": datetime.now(UTC).isoformat(),
        "mode": args.mode,
        "model": args.model,
        "stage_a_cold_deck": {},
        "stage_b_catapult_launch": {},
    }

    def _save() -> None:
        report["updated_utc"] = datetime.now(UTC).isoformat()
        results_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    try:
        dcs_runtime.send_request = _spy_send_req  # type: ignore[assignment]
        native_commands.send_request = _spy_send_req  # type: ignore[assignment]
        dcs_actions.send_request = _spy_send_req  # type: ignore[assignment]
        dcs_tools.execute = _spy_dcs_exec  # type: ignore[assignment]

        store.save_settings(
            prev_settings.model_copy(
                update={
                    "dcs_dir": str(dcs_profile),
                    "cockpit_commands": True,
                    "confirm_destructive": True,
                    "auto_countermeasures": False,
                    "auto_engine_management": False,
                    "enabled_sims": ("dcs",),
                    "cloud_model": args.model,
                    "local_interpreter": "lfm" if args.mode == "hybrid" else "none",
                    "voice_tts_enabled": False,
                }
            )
        )

        # Stage A: Cold-deck spawn + moving-carrier body-frame telemetry + voice prep
        if not args.skip_cold:
            cold_targets = tuple(ac for ac in jets if ac in COLD_DECK_JETS)
            for idx, ac in enumerate(cold_targets, start=1):
                print(f"\n=== [Stage A Cold Deck {idx}/{len(cold_targets)}] {ac} ===", flush=True)
                spec = scenario_builder.ScenarioSpec(
                    aircraft=ac,
                    airfield="batumi",
                    start_mode="cold",
                    time_of_day="morning",
                    weather="clear",
                    wind_dir_deg=180,
                    situation="carrier_deck",
                    use_carrier=True,
                    seed=9100 + idx,
                )
                miz = scenario_builder.write_scenario_miz(
                    spec, missions_dir, filename=f"cold_deck_{ac}.miz", overwrite=True
                )
                _load_miz(miz)
                missions.pause(False)
                time.sleep(3.0)
                st = dcs_runtime.bridge_status(dcs_profile)
                telem = _extract_telemetry(st)
                ctx_block = dcsctl.dcs_flight_context_flow(st, "")
                chat_id = store.new_chat(f"Carrier Cold {ac}")
                try:
                    steps = [_speak_and_send(chat_id, phrase) for phrase in COLD_PREP_CALLS[ac]]
                finally:
                    store.delete(chat_id)
                carrier = telem["carrier"]
                bad_markers = (
                    "no cockpit command was sent",
                    "openrouter rejected",
                    "openrouter returned http",
                    "language model unavailable",
                    "timed out",
                    "internal error",
                )

                def _cold_step_ok(
                    step: dict[str, Any], markers: tuple[str, ...] = bad_markers
                ) -> bool:
                    sp = str(step["spoken"]).casefold()
                    rep = str(step["reply"]).casefold()
                    if not (step["wake"] and rep.strip()) or any(m in rep for m in markers):
                        return False
                    if "walk me through" in sp:
                        return not step["fired"]
                    if not step["fired"]:
                        return False
                    checks = (
                        ("unfold wings", ("wing",)),
                        ("hook up", ("catapult", "launch bar", "hook")),
                        ("navigation lights", ("light",)),
                    )
                    return all(
                        any(tok in rep for tok in toks) for key_p, toks in checks if key_p in sp
                    )

                voice_ok = all(_cold_step_ok(s) for s in steps)
                ok = (
                    telem["aircraft"] == ac
                    and bool(carrier["name"])
                    and carrier["distance_m"] is not None
                    and carrier["distance_m"] < 250.0
                    and carrier["speed_mps"] is not None
                    and carrier["speed_mps"] > 5.0
                    and "Carrier:" in ctx_block
                    and voice_ok
                )
                report["stage_a_cold_deck"][ac] = {
                    "ok": ok,
                    "voice_ok": voice_ok,
                    "telemetry": telem,
                    "context_block": ctx_block,
                    "voice_steps": steps,
                }
                print(
                    f"  [Cold Deck {ac}] ok={ok} carrier={carrier}",
                    flush=True,
                )
                _save()

        # Stage B: Live Catapult / Ski-Jump Launch + Salute + Real Liftoff across all jets
        for idx, ac in enumerate(jets, start=1):
            print(f"\n=== [Stage B Live Launch {idx}/{len(jets)}] {ac} ===", flush=True)
            spec = scenario_builder.ScenarioSpec(
                aircraft=ac,
                airfield="batumi",
                start_mode="runway",
                time_of_day="morning",
                weather="clear",
                wind_dir_deg=180,
                situation="carrier_deck",
                use_carrier=True,
                seed=9200 + idx,
            )
            miz = scenario_builder.write_scenario_miz(
                spec, missions_dir, filename=f"launch_deck_{ac}.miz", overwrite=True
            )
            _load_miz(miz)
            missions.pause(False)
            time.sleep(3.5)
            pre_st = dcs_runtime.bridge_status(dcs_profile)
            pre_telem = _extract_telemetry(pre_st)
            print(f"  [Pre-launch] {pre_telem}", flush=True)

            chat_id = store.new_chat(f"Carrier Launch {ac}")
            voice_log: list[dict[str, Any]] = []
            liftoff_samples: list[dict[str, Any]] = []
            gear_step: dict[str, Any] | None = None
            shot_name = ""
            try:
                needs_stick = ac == "A-4E-C"
                stick_pulled = False
                stick_neutralized = False
                for phrase, wait_s in LAUNCH_VOICE_CALLS[ac]:
                    voice_log.append(_speak_and_send(chat_id, phrase, pause_for_stt=True))
                    if wait_s > 0:
                        time.sleep(wait_s)

                # Observe live acceleration & liftoff off the carrier deck.
                # FA-18C, F-14B/A/BU, and Su-33 launch and climb 100% hands-off stick;
                # A-4E-C (1950s hydraulic jet with neutral spawn trim; Scooter.dll holds
                # pitch flat on the shuttle until bow release near ~80 m/s) gets gentle
                # simulated human-pilot back-stick (+0.25) once off the shuttle and
                # neutralizes as soon as a safe positive climb is established.
                peak_ias = pre_telem["ias_mps"] or 0.0
                peak_agl = pre_telem["agl_m"] or 0.0
                peak_vsi = pre_telem["vsi_mps"] or 0.0
                airborne_confirmed = False
                cur = pre_telem
                poll_s = 0.2 if needs_stick else 0.35
                last_stick_at = 0.0
                deadline = time.monotonic() + args.watch_seconds
                while time.monotonic() < deadline:
                    time.sleep(poll_s)
                    cur_st = dcs_runtime.bridge_status(dcs_profile)
                    cur = _extract_telemetry(cur_st)
                    ias = cur["ias_mps"] or 0.0
                    agl = cur["agl_m"] or 0.0
                    vsi = cur["vsi_mps"] or 0.0
                    peak_ias = max(peak_ias, ias)
                    peak_agl = max(peak_agl, agl)
                    peak_vsi = max(peak_vsi, vsi)
                    sample_t = cur["model_time"]
                    if not liftoff_samples or liftoff_samples[-1]["t"] != sample_t:
                        pitch_rad = _f(cur_st, "flight.self.Pitch")
                        liftoff_samples.append(
                            {
                                "t": sample_t,
                                "ias_mps": round(ias, 2),
                                "agl_m": round(agl, 2),
                                "vsi_mps": round(vsi, 2),
                                "pitch_deg": (
                                    round(pitch_rad * 57.2958, 1) if pitch_rad is not None else None
                                ),
                                "gear": cur["gear"],
                                "flaps": cur["flaps"],
                                "carrier_dist_m": cur["carrier"]["distance_m"],
                                "last": cur["last"],
                            }
                        )
                    off_shuttle = ias >= 78.0 or (ias >= 65.0 and vsi < -0.15)
                    if (
                        needs_stick
                        and not stick_neutralized
                        and off_shuttle
                        and (
                            not stick_pulled
                            or (vsi < 2.0 and time.monotonic() - last_stick_at >= 0.4)
                        )
                    ):
                        dcs_runtime.send_locked_request(
                            dcs_profile, "axis axis_a2001cdnil_0.250000", wait_timeout=0.5
                        )
                        stick_pulled = True
                        last_stick_at = time.monotonic()
                    if stick_pulled and not stick_neutralized and (vsi >= 6.0 or agl >= 32.0):
                        _, ack_st = dcs_runtime.send_locked_request(
                            dcs_profile, "axis axis_a2001cdnil_0.000000", wait_timeout=1.0
                        )
                        if ack_st and not str(ack_st.get("last", "")).lower().startswith(
                            "rejected:"
                        ):
                            stick_neutralized = True
                    if ias >= 55.0 and agl >= 28.0 and (vsi >= 1.0 or agl >= 40.0):
                        airborne_confirmed = True
                        break
                if stick_pulled and not stick_neutralized:
                    dcs_runtime.send_locked_request(
                        dcs_profile, "axis axis_a2001cdnil_0.000000", wait_timeout=1.0
                    )

                print(
                    f"  [Launch Watch] airborne={airborne_confirmed} stick={stick_pulled} "
                    f"peak_ias={peak_ias:.1f}m/s peak_agl={peak_agl:.1f}m "
                    f"peak_vsi={peak_vsi:.1f}m/s rpm=({cur['rpm_l']},{cur['rpm_r']})",
                    flush=True,
                )
                shot_name = f"cv_{ac.lower().replace('-', '_')}_{int(time.time()) % 100000}"
                if airborne_confirmed:
                    # Capture airborne departure off the bow, then retract gear via voice.
                    dcs_runtime.send_request(dcs_profile, f"shot {shot_name}")
                    time.sleep(0.5)
                    gear_step = _speak_and_send(chat_id, "Hey Joker, gear up", pause_for_stt=True)
                    time.sleep(1.5)
                else:
                    dcs_runtime.send_request(dcs_profile, f"shot {shot_name}")
                    time.sleep(0.8)
            finally:
                store.delete(chat_id)

            post_st = dcs_runtime.bridge_status(dcs_profile)
            post_telem = _extract_telemetry(post_st)
            gear_up_ok = bool(
                gear_step
                and gear_step["wake"]
                and gear_step["fired"]
                and (
                    (post_telem["gear"] is not None and post_telem["gear"] < 0.99)
                    or (
                        "confirmed=true" in gear_step["reply"].casefold()
                        and any("gear" in str(f).lower() for f in gear_step["fired"])
                    )
                )
            )
            voice_ok = bool(voice_log) and all(
                bool(v.get("wake"))
                and bool(v.get("fired"))
                and "not confirmed" not in str(v.get("reply", "")).casefold()
                and "unavailable" not in str(v.get("reply", "")).casefold()
                for v in voice_log
            )
            ok = (
                pre_telem["aircraft"] == ac
                and bool(pre_telem["carrier"]["name"])
                and airborne_confirmed
                and voice_ok
                and gear_up_ok
            )
            report["stage_b_catapult_launch"][ac] = {
                "ok": ok,
                "airborne_confirmed": airborne_confirmed,
                "gear_up_ok": gear_up_ok,
                "pilot_stick_rotation": stick_pulled,
                "peak_ias_mps": round(peak_ias, 2),
                "peak_agl_m": round(peak_agl, 2),
                "peak_vsi_mps": round(peak_vsi, 2),
                "pre_launch": pre_telem,
                "post_launch": post_telem,
                "voice_steps": voice_log,
                "gear_up_step": gear_step,
                "screenshot": shot_name,
                "sample_count": len(liftoff_samples),
                "samples_head": liftoff_samples[:20],
                "samples_tail": liftoff_samples[-6:],
            }
            print(
                f"  [RESULT {ac}] ok={ok} post_gear={post_telem['gear']} shot={shot_name}",
                flush=True,
            )
            _save()
    finally:
        dcs_runtime.send_request = orig_send_req  # type: ignore[assignment]
        native_commands.send_request = orig_native_send_req  # type: ignore[assignment]
        dcs_actions.send_request = orig_actions_send_req  # type: ignore[assignment]
        dcs_tools.execute = orig_dcs_exec  # type: ignore[assignment]
        try:
            _close_dcs()
        finally:
            store.save_settings(prev_settings)
            stage_dir = dcs_profile / "dcsctl" / "stage"
            for slot in ("carrier_0", "carrier_1"):
                (stage_dir / f"{slot}.miz").unlink(missing_ok=True)

    a_vals = list(report["stage_a_cold_deck"].values())
    b_vals = list(report["stage_b_catapult_launch"].values())
    print(
        f"\n=== CARRIER TRIAL SUMMARY ===\n"
        f"Stage A Cold Deck: {sum(1 for r in a_vals if r['ok'])}/{len(a_vals)}\n"
        f"Stage B Catapult/Ski-Jump Launch: {sum(1 for r in b_vals if r['ok'])}/{len(b_vals)}\n"
        f"Results: {results_path}",
        flush=True,
    )
    if any(not r["ok"] for r in a_vals) or any(not r["ok"] for r in b_vals):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
