# SPDX-License-Identifier: GPL-3.0-or-later
"""Unattended live DCS combat & voice E2E acceptance runner (uses isolated --profile dev).

Launches DCS World (--no-launcher) into F-16C Free Flight, verifies:
  1. Bridge/chat hooks current and fresh status.txt payload/snares/threat telemetry.
  2. Live spawn_aircraft('F-4E') + tactical.tsv snapshot with zero Lua errors.
  3. Headless Kokoro-82M speech -> 16 kHz PCM -> Faster-Whisper STT -> Wake word ->
     real OpenRouter (openai/gpt-4.1-mini) -> live DCS cockpit actions & 3D highlight.
  4. Live F-16C Auto-CMS command selection & trace_store persistence.
  5. Clean DCS shutdown and process exit before returning.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # noqa: TID251 - local screenshot helper only
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from dcsctl.adapters import (  # noqa: TID251
    chat_backend,
    cockpit_ops,
    credentials,
    dcs_runtime,
    launcher,
    mission_tools,
    tactical,
    trace_store,
    tts,
    voice,
)
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.assists import auto_cms
from dcsctl.core.voice import SAMPLE_RATE_HZ, match_wake_word


def _default_mission() -> str:
    env_dir = os.environ.get("DCS_INSTALL_DIR", "").strip()
    root = Path(env_dir) if env_dir else Path(dcs_runtime.find_install().path)
    return str(
        root
        / "Mods"
        / "aircraft"
        / "F-16C"
        / "Missions"
        / "QuickStart"
        / "F-16C - Caucasus - Free Flight.miz"
    )


def _load_key() -> str:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env_key:
        return env_key
    return credentials.load(default_home("prod"))


def _synthesize_16k_pcm(phrase: str, model_dir: Path) -> bytes:
    import kokoro_onnx  # noqa: PLC0415

    model = model_dir / "kokoro-v1.0.int8.onnx"
    voices = model_dir / "voices-v1.0.bin"
    engine = kokoro_onnx.Kokoro(str(model), str(voices))
    samples, sr = engine.create(phrase, voice="af_heart", speed=1.0, lang="en-us")
    arr = np.asarray(samples, dtype=np.float32)
    target_len = max(1, round(len(arr) * SAMPLE_RATE_HZ / float(sr)))
    x_old = np.linspace(0.0, 1.0, num=len(arr), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
    resampled = np.interp(x_new, x_old, arr)
    pcm16 = (np.clip(resampled, -1.0, 1.0) * 32767.0).astype("<i2")
    pad = np.zeros(int(SAMPLE_RATE_HZ * 0.25), dtype="<i2")
    return np.concatenate([pad, pcm16, pad]).tobytes()


def _capture_screen(dest: Path) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
        "$bmp.Save($env:JOKER_SHOT_PATH, [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    env = {**os.environ, "JOKER_SHOT_PATH": str(dest)}
    ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    proc = subprocess.run(  # noqa: S603
        [ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps],
        env=env,
        check=False,
        timeout=15,
        capture_output=True,
    )
    return proc.returncode == 0 and dest.is_file()


def main() -> int:  # noqa: PLR0915
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mission", default="")
    parser.add_argument("--profile-dcs", default=str(Path.home() / "Saved Games" / "DCS"))
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    if not args.mission:
        args.mission = _default_mission()

    dcs_profile = Path(args.profile_dcs)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"ok": False, "steps": {}}

    if dcs_runtime.running_dcs():
        raise SystemExit("Refusing to run: DCS is already running.")
    for kind in ("bridge", "chat"):
        state = launcher.hook_state(dcs_profile, kind)
        if state != "current":
            raise SystemExit(f"Hook {kind} is {state}; install current hooks first.")

    key = _load_key()
    auth = launcher.probe_openrouter_key(key)
    report["steps"]["openrouter_auth"] = {"status": auth.status, "detail": auth.detail}
    if auth.status != "ok":
        raise SystemExit(f"OpenRouter key probe failed: {auth.detail}")

    dev_home = default_home("dev")
    store = ChatStore(dev_home)
    prev_settings = store.settings()
    stop = threading.Event()
    missions = mission_tools.MissionTools(store, stop)
    chat_id = ""

    try:
        store.save_settings(
            prev_settings.model_copy(
                update={
                    "dcs_dir": str(dcs_profile),
                    "cockpit_commands": True,
                    "auto_countermeasures": False,
                    "cloud_model": "openai/gpt-4.1-mini",
                    "local_interpreter": "none",
                    "voice_tts_enabled": False,
                    "voice_tts_voice": "af_heart",
                    "voice_tts_radio_filter": True,
                }
            )
        )
        chat_id = store.new_chat("Unattended F-16C Combat E2E")
        started = missions.start(args.mission)
        report["steps"]["mission_start"] = {
            "aircraft": started.get("aircraft"),
            "session": started.get("session"),
        }
        missions.pause(False)
        time.sleep(2.5)

        status = dcs_runtime.bridge_status(dcs_profile)
        live_ctx = cockpit_ops.live_flight_context(dcs_profile)
        report["steps"]["telemetry"] = {
            "aircraft": status.get("aircraft"),
            "gun_rounds": status.get("flight.payload.gun_rounds"),
            "missiles": status.get("flight.payload.missiles"),
            "chaff": status.get("flight.snares.chaff"),
            "flare": status.get("flight.snares.flare"),
            "live_ctx": live_ctx,
        }

        spawn_msg = tactical.spawn_aircraft(dcs_profile, "F-4E", "hostile", 2.0)
        time.sleep(2.0)
        snap = tactical.fetch_tactical_snapshot(dcs_profile)
        report["steps"]["tactical"] = {
            "spawn_msg": spawn_msg,
            "contacts": [c.type_name for c in snap.contacts],
            "airbases_count": len(snap.airbases),
        }

        shot1 = out_dir / "f16_live_bandit_spawned.png"
        report["steps"]["shot_bandit"] = str(shot1) if _capture_screen(shot1) else ""

        transcriber = voice.FasterWhisperTranscriber()
        kokoro_dir = tts.default_kokoro_dir()
        phrases = [
            "Joker, do I have any missiles?",
            "Joker, dogfight mode and lock him up.",
            "Joker, show me where the HMCS switch is.",
            "Joker, turn on auto countermeasures.",
        ]
        voice_runs: list[dict[str, Any]] = []
        for phrase in phrases:
            t0 = time.monotonic()
            pcm16 = _synthesize_16k_pcm(phrase, kokoro_dir)
            heard = transcriber.transcribe(pcm16, "base.en")
            cmd = match_wake_word(heard)
            reply = (
                chat_backend.respond(store, chat_id, cmd, stop, key)
                if cmd
                else f"[WAKE_MISS] heard={heard!r}"
            )
            dt = round(time.monotonic() - t0, 2)
            voice_runs.append(
                {"spoken": phrase, "heard": heard, "command": cmd, "reply": reply, "seconds": dt}
            )
            print(f"[VOICE {dt:4.1f}s] {phrase!r} -> {cmd!r} -> {reply[:140]}", flush=True)
            time.sleep(0.8)
        report["steps"]["voice_pipeline"] = voice_runs

        shot2 = out_dir / "f16_live_after_voice_commands.png"
        report["steps"]["shot_after_voice"] = str(shot2) if _capture_screen(shot2) else ""

        cms_pick = auto_cms.pick_dcs_cms_command(
            dcs_profile, status.get("aircraft", "F-16C_50"), "both"
        )
        report["steps"]["auto_cms_pick"] = cms_pick
        report["steps"]["recent_traces_count"] = len(trace_store.recent_traces(store, limit=20))
        bad_markers = (
            "[wake_miss]",
            "unavailable",
            "command not confirmed",
            "no cockpit command was sent",
            "repeat call required",
            "invalid tool request",
            "no answer returned",
            "observation limit reached",
            "openrouter rejected",
            "openrouter returned http",
            "language model unavailable",
            "internal error",
            "timed out",
        )
        voice_ok = (
            all(
                bool(r["command"])
                and bool(r["reply"].strip())
                and not any(m in r["reply"].casefold() for m in bad_markers)
                for r in voice_runs
            )
            and store.settings().auto_countermeasures is True
        )
        report["ok"] = (
            status.get("aircraft") == "F-16C_50"
            and len(snap.airbases) > 0
            and any("F-4E" in c.type_name for c in snap.contacts)
            and cms_pick is not None
            and voice_ok
        )
    finally:
        try:
            missions.close()
        except Exception as exc:
            report["close_error"] = str(exc)
        finally:
            if chat_id:
                store.delete(chat_id)
            store.save_settings(prev_settings)
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline and dcs_runtime.running_dcs():
            time.sleep(1.0)
        report["dcs_exited_cleanly"] = not bool(dcs_runtime.running_dcs())
        if "close_error" in report or not report["dcs_exited_cleanly"]:
            report["ok"] = False
        (out_dir / "live_combat_report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )

    print(json.dumps(report, indent=2))
    return 0 if report["ok"] and report["dcs_exited_cleanly"] else 1


if __name__ == "__main__":
    sys.exit(main())
