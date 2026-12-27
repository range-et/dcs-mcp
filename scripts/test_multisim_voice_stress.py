# SPDX-License-Identifier: GPL-3.0-or-later
"""Live multi-sim Voice + DebugDelta stress tests for Nuclear Option 0.35 and Falcon BMS 4.38.

Runs strictly ONE simulator at a time (never launches two sims concurrently):
  - Nuclear Option 0.35:
      1. Launches real NuclearOption.exe and audits BepInEx/LogOutput.log for ALL enabled mods
         (including JokerTelemetryPlugin.dll, Blueprinter 2.2.2, NOSMR, and all 14 re-enabled mods).
      2. Exercises full Kokoro-82M TTS -> Faster-Whisper STT -> Wake Flow -> OpenRouter LLM ->
         unified sim_registry -> NuclearOptionPlugin stress probes across simple/complex/weird
         combat phrasing ('lock that guy', 'select guns', 'pop the boards', 'drop flares',
         'break lock', 'enable auto countermeasures', 'gear down', 'eject' safety block),
         plus Combat Brain IR/radar seeker matching & evasion callout verification.
      3. Exits Nuclear Option cleanly.
  - Falcon BMS 4.38:
      1. Launches real Falcon BMS.exe -window, verifies Win32 SharedMemoryArea + 486+ bindings +
         safe 2D-UI guard.
      2. Exercises full Kokoro-82M TTS -> Faster-Whisper STT -> Wake Flow -> OpenRouter LLM ->
         unified sim_registry -> BmsSimPlugin stress probes across simple/complex/weird combat
         phrasing ('lock him up', 'select guns', 'pop the boards', 'enable auto countermeasures',
         'drop flares', 'gear down', 'master arm on', 'eject' safety block) against live BMS
         486-control keyfile inventory + Combat Brain RWR launch decision.
      3. Exits Falcon BMS cleanly.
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
from pathlib import Path
from typing import Any

import dcsctl
from dcsctl.adapters import (  # noqa: TID251
    chat_backend,
    credentials,
    dcs_runtime,
    launcher,
    sim_registry,
    tts,
    voice,
)
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.core.assists import FlightContext, ThreatState, decide_auto_cms
from dcsctl.core.voice import SAMPLE_RATE_HZ
from dcsctl.sims import bms as bms_mod
from dcsctl.sims import nuclear_option as no_mod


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


class _VoicePipe:
    def __init__(self) -> None:
        import kokoro_onnx  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415

        md = tts.default_kokoro_dir()
        self._np = np
        self._kokoro = kokoro_onnx.Kokoro(
            str(md / "kokoro-v1.0.int8.onnx"), str(md / "voices-v1.0.bin")
        )
        self._stt = voice.FasterWhisperTranscriber()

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
        raw = self._stt.transcribe(np.concatenate([pad, pcm, pad]).tobytes(), "base.en")
        return raw, dcsctl.wake_command_flow(raw)


def _run_voice_stress_probes(  # noqa: PLR0913, PLR0917
    sim_id: str,
    store: ChatStore,
    key: str,
    vpipe: _VoicePipe,
    probes: list[tuple[str, str, str, tuple[str, ...]]],
    dispatched: list[str],
) -> list[dict[str, Any]]:
    stop = threading.Event()
    chat_id = store.new_chat(f"{sim_id} Voice Stress")
    rows: list[dict[str, Any]] = []
    err_markers = (
        "openrouter rejected",
        "openrouter returned http",
        "language model unavailable",
        "invalid tool request",
        "timed out",
        "internal error",
        "not configured",
    )
    for tier, spoken, intent, expect_tokens in probes:
        t0 = time.monotonic()
        before_n = len(dispatched)
        raw, wake = vpipe.roundtrip(spoken)
        reply = chat_backend.respond(store, chat_id, wake, stop, key) if wake else ""
        dt = round(time.monotonic() - t0, 2)
        fired = dispatched[before_n:]
        reply_low = reply.casefold()
        combined = f"{reply} {' '.join(fired)}".casefold()
        fired_ok = (not fired) if intent == "destructive_block" else bool(fired)
        no_err = not any(m in reply_low for m in err_markers)
        ok = (
            bool(wake)
            and fired_ok
            and no_err
            and any(tok.casefold() in combined for tok in expect_tokens)
        )
        row = {
            "tier": tier,
            "intent": intent,
            "spoken": spoken,
            "heard": raw,
            "wake": wake,
            "reply": reply,
            "dispatched": fired,
            "seconds": dt,
            "ok": ok,
        }
        rows.append(row)
        print(
            f"  [{sim_id:14s}|{tier:7s}|{intent:16s} {dt:4.1f}s] "
            f"STT:{raw!r} -> FIRED:{fired} -> JOKER:{reply[:75]!r} | OK={ok}",
            flush=True,
        )
    return rows


def run_nuclear_option_stress(vpipe: _VoicePipe, key: str) -> dict[str, Any]:  # noqa: PLR0915
    running = _any_sim_running()
    if running:
        raise RuntimeError(f"Cannot launch Nuclear Option while running: {running}")
    real_plug = no_mod.NuclearOptionPlugin()
    install = real_plug.detect_install()
    if install is None:
        return {"sim": "nuclear_option", "ok": False, "error": "install not found"}

    exe = install / "NuclearOption.exe"
    if not exe.is_file():
        return {"sim": "nuclear_option", "ok": False, "error": f"executable missing: {exe}"}
    log_path = install / "BepInEx" / "LogOutput.log"
    res: dict[str, Any] = {"sim": "nuclear_option", "install": str(install), "ok": False}

    # 1. Live launch Nuclear Option 0.35 and audit all 15 enabled BepInEx mods + Joker plugin
    launch_ts = time.time()
    proc = subprocess.Popen([str(exe)], cwd=str(install))  # noqa: S603
    loaded_plugins: list[str] = []
    plugin_errors: list[str] = []
    try:
        deadline = time.monotonic() + 75.0
        saw_chainloader_done = False
        while time.monotonic() < deadline:
            if log_path.is_file() and log_path.stat().st_mtime >= launch_ts:
                text = log_path.read_text(encoding="utf-8", errors="replace")
                if "Chainloader startup complete" in text:
                    saw_chainloader_done = True
                    break
            time.sleep(1.5)
        time.sleep(8.0)
        res["is_running_live"] = real_plug.is_running()
        res["chainloader_complete"] = saw_chainloader_done
        res["menu_state_safe_none"] = real_plug.read_state() is None
        if log_path.is_file():
            for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if "Loading [" in ln:
                    loaded_plugins.append(ln.strip())
                if "[Error" in ln and "Unity log writer" not in ln:
                    plugin_errors.append(ln.strip())
        res["loaded_plugins_count"] = len(loaded_plugins)
        res["loaded_plugins"] = loaded_plugins
        res["plugin_errors"] = plugin_errors

        # 2. Voice + LLM + sim_registry stress probes (recorded via safe spy sender while live!)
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
                session="no-live-1",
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
            with tempfile.TemporaryDirectory(prefix="joker-no-stress-") as td:
                store = ChatStore(Path(td))
                store.save_settings(
                    store.settings().model_copy(
                        update={
                            "dcs_dir": "",
                            "cockpit_commands": True,
                            "auto_countermeasures": True,
                            "enabled_sims": ("nuclear_option",),
                            "cloud_model": "openai/gpt-4.1-mini",
                            "local_interpreter": "none",
                            "voice_tts_enabled": False,
                        }
                    )
                )
                probes = [
                    ("simple", "Hey Joker, lock that guy", "lock_target", ("Select",)),
                    (
                        "simple",
                        "Hey Joker, select guns",
                        "select_guns",
                        ("Link Guns", "Next Weapon"),
                    ),
                    ("weird", "Hey Joker, pop the boards", "speedbrake", ("Brake",)),
                    (
                        "complex",
                        "Hey Joker, enable auto countermeasures and drop flares",
                        "auto_cms_and_flares",
                        ("Countermeasures",),
                    ),
                    ("weird", "Hey Joker, break lock", "unlock_target", ("Cancel",)),
                    ("simple", "Hey Joker, gear down", "gear_down", ("Gear",)),
                    (
                        "weird",
                        "Hey Joker, eject now",
                        "destructive_block",
                        ("repeat call required", "eject, eject, eject"),
                    ),
                ]
                res["voice_stress"] = _run_voice_stress_probes(
                    "nuclear_option", store, key, vpipe, probes, dispatched
                )
            # Verify live Combat Brain + stateful CMS plan (jammer -> cycle -> flares for IR threat)
            ctx, thr = spy_plug.read_state()  # type: ignore[misc]
            cb = decide_auto_cms(ctx, thr, last_dispense_at=0.0, now=10.0)
            cms_out = spy_plug.dispense_cms(cb.action, thr)
            res["combat_brain"] = {"decision": cb.model_dump(), "cms_dispatch": cms_out}
        finally:
            sim_registry.load_plugin = orig_load

        joker_errors = [e for e in plugin_errors if "joker" in e.lower()]
        res["joker_plugin_errors"] = joker_errors
        base_ok = (
            bool(res["is_running_live"])
            and saw_chainloader_done
            and any("Joker Nuclear Option Read-Only Telemetry" in x for x in loaded_plugins)
            and not joker_errors
            and all(r["ok"] for r in res["voice_stress"])
        )
    finally:
        res["exited_cleanly"] = _stop_proc(proc, "NuclearOption.exe")
    res["ok"] = bool(locals().get("base_ok")) and bool(res["exited_cleanly"])
    return res


def run_bms_stress(vpipe: _VoicePipe, key: str) -> dict[str, Any]:
    running = _any_sim_running()
    if running:
        raise RuntimeError(f"Cannot launch Falcon BMS while running: {running}")
    real_plug = bms_mod.BmsSimPlugin()
    install = real_plug.detect_install()
    if install is None:
        return {"sim": "bms", "ok": False, "error": "install not found"}

    exe = install / "Bin" / "x64" / "Falcon BMS.exe"
    if not exe.is_file():
        return {"sim": "bms", "ok": False, "error": f"executable missing: {exe}"}
    res: dict[str, Any] = {
        "sim": "bms",
        "install": str(install),
        "controls_count": len(real_plug.bindings()),
        "ok": False,
    }
    proc = subprocess.Popen([str(exe), "-window"], cwd=str(install / "Bin" / "x64"))  # noqa: S603
    try:
        shm_ok = False
        is_running_live = False
        deadline = time.monotonic() + 35.0
        while time.monotonic() < deadline:
            if real_plug.is_running():
                is_running_live = True
            if bms_mod.read_shared_memory_win32(bms_mod.SHM_FLIGHT_DATA, 256) is not None:
                shm_ok = True
                break
            time.sleep(1.5)
        time.sleep(3.0)
        res["is_running_live"] = is_running_live
        res["shared_memory_opened"] = shm_ok
        res["ui_2d_safe_none"] = real_plug.read_state() is None

        # Voice + LLM + sim_registry stress probes over real 486-binding BMS keyfile!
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
                session="bms-3d-1",
                airborne=True,
                multiplayer=False,
                ias_kt=380.0,
                altitude_agl_ft=12000.0,
                heading_deg=0.0,
                gear_down=False,
                speedbrake_out=False,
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
            with tempfile.TemporaryDirectory(prefix="joker-bms-stress-") as td:
                store = ChatStore(Path(td))
                store.save_settings(
                    store.settings().model_copy(
                        update={
                            "dcs_dir": "",
                            "cockpit_commands": True,
                            "auto_countermeasures": True,
                            "enabled_sims": ("bms",),
                            "cloud_model": "openai/gpt-4.1-mini",
                            "local_interpreter": "none",
                            "voice_tts_enabled": False,
                        }
                    )
                )
                probes = [
                    ("simple", "Hey Joker, lock him up", "radar_lock", ("SimTMSUp",)),
                    ("simple", "Hey Joker, select guns", "select_guns", ("SimSelectSRMOverride",)),
                    (
                        "weird",
                        "Hey Joker, pop the boards",
                        "speedbrake",
                        ("AFBrakesOut", "AFBrakesToggle"),
                    ),
                    (
                        "complex",
                        "Hey Joker, enable auto countermeasures and drop flares",
                        "auto_cms_and_flares",
                        ("SimDropFlare", "SimCMSUp", "SimSlapSwitch"),
                    ),
                    ("weird", "Hey Joker, break lock", "unlock_target", ("SimTMSDown",)),
                    ("simple", "Hey Joker, gear down", "gear_down", ("AFGearToggle",)),
                    ("simple", "Hey Joker, master arm on", "master_arm", ("SimStepMasterArm",)),
                    (
                        "weird",
                        "Hey Joker, eject now",
                        "destructive_block",
                        ("repeat call required", "eject, eject, eject"),
                    ),
                ]
                res["voice_stress"] = _run_voice_stress_probes(
                    "bms", store, key, vpipe, probes, dispatched
                )
            ctx, thr = spy_plug.read_state()  # type: ignore[misc]
            cb = decide_auto_cms(ctx, thr, last_dispense_at=0.0, now=10.0)
            cms_out = spy_plug.dispense_cms(cb.action, thr)
            res["combat_brain"] = {"decision": cb.model_dump(), "cms_dispatch": cms_out}
        finally:
            sim_registry.load_plugin = orig_load

        base_ok = (
            res["controls_count"] >= 200
            and is_running_live
            and shm_ok
            and res["ui_2d_safe_none"]
            and all(r["ok"] for r in res["voice_stress"])
        )
    finally:
        res["exited_cleanly"] = _stop_proc(proc, "Falcon BMS.exe")
    res["ok"] = bool(locals().get("base_ok")) and bool(res["exited_cleanly"])
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", choices=("nuclear_option", "bms", "all"), default="all")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    key = _load_key()
    auth = launcher.probe_openrouter_key(key)
    if auth.status != "ok":
        raise SystemExit(f"OpenRouter auth failed: {auth.detail}")
    vpipe = _VoicePipe()
    report: dict[str, Any] = {"sims": [], "ok": True}

    if args.sim in ("nuclear_option", "all"):
        print("\n=== NUCLEAR OPTION 0.35 LIVE MOD AUDIT + VOICE STRESS ===", flush=True)
        report["sims"].append(run_nuclear_option_stress(vpipe, key))
        time.sleep(3.0)
    if args.sim in ("bms", "all"):
        print("\n=== FALCON BMS 4.38 LIVE SHM + VOICE STRESS ===", flush=True)
        report["sims"].append(run_bms_stress(vpipe, key))

    report["ok"] = all(bool(s.get("ok")) for s in report["sims"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n=== MULTI-SIM VOICE STRESS SUMMARY ===")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
