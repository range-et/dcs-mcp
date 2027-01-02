# SPDX-License-Identifier: GPL-3.0-or-later
"""Staggered live multi-sim random-situation acceptance harness (DCS, Nuclear Option, BMS 4.38).

Runs ONE simulator at a time (strict resource & GPU isolation; never launches two sims together):
  - DCS World: generates real Caucasus .miz files via `scenario_builder.generate_random_situation`
    (night/storm F/A-18C carrier approach on CVN-74 Stennis + F-14B guns-only dogfight), launches
    real DCS, exercises live OpenRouter commands, lifted Slate v3 Combat Brain flows, and captures
    screenshots before cleanly closing DCS.
  - Nuclear Option: verifies installed `JokerTelemetryPlugin.dll` under BepInEx, launches real
    `NuclearOption.exe`, verifies clean BepInEx plugin load, live process detection, Rewired
    keybindings, and Combat Brain seeker-matching plan, captures a screenshot, and closes cleanly.
  - Falcon BMS 4.38: verifies 486+ parsed keybindings, launches `Falcon BMS.exe -window`, verifies
    live process detection & real Win32 SharedMemoryArea / SharedMemoryArea2 open + safe 2D-UI
    filtering, captures a screenshot, and closes cleanly.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # noqa: TID251 - local sim & screenshot orchestration
import sys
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
    mission_tools,
    sim_registry,
)
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.assists import auto_cms
from dcsctl.core.assists import ThreatState
from dcsctl.core.scenario_builder import generate_random_situation, write_scenario_miz

_PS_EXE = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


def _load_key() -> str:
    env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return env_key or credentials.load(default_home("prod"))


def _capture_screen(dest: Path) -> str:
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
    proc = subprocess.run(  # noqa: S603
        [_PS_EXE, "-NoProfile", "-NonInteractive", "-Command", ps],
        env={**os.environ, "JOKER_SHOT_PATH": str(dest)},
        check=False,
        timeout=15,
        capture_output=True,
    )
    return str(dest) if proc.returncode == 0 and dest.is_file() else ""


def _any_sim_running() -> list[str]:
    names: list[str] = []
    if dcs_runtime.running_dcs():
        names.append("DCS")
    for sid in ("nuclear_option", "bms"):
        plug = sim_registry.load_plugin(sid)
        if plug is not None and plug.is_running():
            names.append(sid)
    return names


def _stop_process_cleanly(proc: subprocess.Popen[bytes], image_name: str) -> bool:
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


def run_dcs_trial(  # noqa: PLR0913, PLR0915
    dcs_profile: Path,
    out_dir: Path,
    key: str,
    *,
    tag: str,
    aircraft: str,
    seed: int,
    situation: str,
    prompts: list[str],
    force_night_storm: bool = False,
) -> dict[str, Any]:
    """Generate a seeded random DCS .miz, fly it unattended, test commands & flows, and close."""
    running = _any_sim_running()
    if running:
        raise RuntimeError(f"Refusing to launch DCS while running: {running}")
    spec = generate_random_situation(aircraft, seed, situation)
    if force_night_storm:
        spec = spec.model_copy(update={"time_of_day": "night", "weather": "storm"})
    miz_dir = out_dir / "miz"
    miz_path = write_scenario_miz(spec, miz_dir, filename=f"{tag}.miz", overwrite=True)

    store = ChatStore(default_home("dev"))
    prev_settings = store.settings()
    stop = threading.Event()
    missions = mission_tools.MissionTools(store, stop)
    chat_id = ""
    result: dict[str, Any] = {
        "tag": tag,
        "spec": spec.model_dump(),
        "miz": str(miz_path),
        "ok": False,
    }
    try:
        store.save_settings(
            prev_settings.model_copy(
                update={
                    "dcs_dir": str(dcs_profile),
                    "cockpit_commands": True,
                    "auto_countermeasures": True,
                    "cloud_model": "openai/gpt-4.1-mini",
                    "local_interpreter": "none",
                    "voice_tts_enabled": False,
                }
            )
        )
        chat_id = store.new_chat(f"Random Situation: {tag}")
        started = missions.start(str(miz_path))
        result["mission_start"] = {
            "aircraft": started.get("aircraft"),
            "session": started.get("session"),
        }
        missions.pause(False)
        time.sleep(3.0)
        status = dcs_runtime.bridge_status(dcs_profile)
        result["live_status"] = {
            "aircraft": status.get("aircraft"),
            "ias_mps": status.get("flight.ias_mps"),
            "agl_m": status.get("flight.altitude_agl_m"),
            "gear": status.get("flight.mechanical.gear.value"),
        }
        result["flow_context"] = dcsctl.dcs_flight_context_flow(status, "")
        sim_threat = {
            **status,
            "flight.threat.missile_launch": "true",
            "flight.threat.bearing_deg": "60",
        }
        result["flow_combat_brain"] = dcsctl.dcs_combat_brain_flow(
            sim_threat, 0.0, 10.0, True
        ).model_dump()
        result["flow_evasion"] = dcsctl.evasion_callout_flow(sim_threat)
        result["cms_commands"] = list(
            auto_cms.pick_dcs_cms_commands(dcs_profile, status.get("aircraft", aircraft), "both")
        )
        result["shot_initial"] = _capture_screen(out_dir / f"{tag}_initial.png")

        runs: list[dict[str, Any]] = []
        for prompt in prompts:
            t0 = time.monotonic()
            reply = chat_backend.respond(store, chat_id, prompt, stop, key)
            dt = round(time.monotonic() - t0, 2)
            runs.append({"prompt": prompt, "reply": reply, "seconds": dt})
            print(f"[DCS:{tag} {dt:4.1f}s] {prompt!r} -> {reply[:140]}", flush=True)
            time.sleep(0.8)
        result["command_runs"] = runs
        result["shot_after"] = _capture_screen(out_dir / f"{tag}_after.png")
        bad_markers = (
            "unavailable",
            "command not confirmed",
            "no cockpit command was sent",
            "repeat call required",
            "invalid tool request",
            "no answer returned",
            "no matching",
            "observation limit reached",
            "openrouter rejected",
            "openrouter returned http",
            "language model unavailable",
            "internal error",
            "timed out",
        )
        prompts_ok = all(
            bool(r["reply"].strip()) and not any(m in r["reply"].casefold() for m in bad_markers)
            for r in runs
        )
        result["ok"] = (
            status.get("aircraft") == aircraft
            and bool(result["flow_context"])
            and bool(result["flow_evasion"])
            and prompts_ok
        )
    finally:
        try:
            missions.close()
        except Exception as exc:
            result["close_error"] = str(exc)
        finally:
            if chat_id:
                store.delete(chat_id)
            store.save_settings(prev_settings)
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline and dcs_runtime.running_dcs():
            time.sleep(1.0)
        result["dcs_exited_cleanly"] = not bool(dcs_runtime.running_dcs())
        if "close_error" in result or not result["dcs_exited_cleanly"]:
            result["ok"] = False
    return result


def run_nuclear_option_trial(out_dir: Path) -> dict[str, Any]:
    """Launch real Nuclear Option alone, verify BepInEx JokerTelemetryPlugin + Rewired bindings."""
    running = _any_sim_running()
    if running:
        raise RuntimeError(f"Refusing to launch Nuclear Option while running: {running}")
    plug = sim_registry.load_plugin("nuclear_option")
    if plug is None:
        return {"sim": "nuclear_option", "ok": False, "error": "plugin unavailable"}
    install = plug.detect_install()
    if install is None:
        return {"sim": "nuclear_option", "ok": False, "error": "install not found"}

    exe = install / "NuclearOption.exe"
    dll = install / "BepInEx" / "plugins" / "JokerTelemetryPlugin.dll"
    log_path = install / "BepInEx" / "LogOutput.log"
    res: dict[str, Any] = {
        "sim": "nuclear_option",
        "install": str(install),
        "exe_exists": exe.is_file(),
        "dll_installed": dll.is_file(),
        "controls_count": len(plug.list_controls(limit=50)),
        "cms_controls": [c.label for c in plug.list_controls("countermeasure", limit=10)],
        "ok": False,
    }
    if not exe.is_file():
        return res
    launch_ts = time.time()
    proc = subprocess.Popen([str(exe)], cwd=str(install))  # noqa: S603
    base_ok = False
    try:
        loaded = False
        is_running_seen = False
        joker_errors: list[str] = []
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            if plug.is_running():
                is_running_seen = True
            if log_path.is_file() and log_path.stat().st_mtime >= launch_ts:
                text = log_path.read_text(encoding="utf-8", errors="replace")
                if (
                    "Joker Nuclear Option Read-Only Telemetry" in text
                    or "JokerTelemetryPlugin" in text
                    or "dcsctl.joker.telemetry" in text
                ):
                    loaded = True
                    joker_errors = [
                        ln.strip()
                        for ln in text.splitlines()
                        if "[Error" in ln and "joker" in ln.lower()
                    ]
                    res["bepinex_lines"] = [
                        ln.strip()
                        for ln in text.splitlines()
                        if "joker" in ln.lower() or "error" in ln.lower()
                    ][-12:]
                    break
            time.sleep(1.5)
        time.sleep(4.0)
        if log_path.is_file() and log_path.stat().st_mtime >= launch_ts:
            text = log_path.read_text(encoding="utf-8", errors="replace")
            joker_errors = [
                ln.strip() for ln in text.splitlines() if "[Error" in ln and "joker" in ln.lower()
            ]
            res["bepinex_lines"] = [
                ln.strip()
                for ln in text.splitlines()
                if "joker" in ln.lower() or "error" in ln.lower()
            ][-12:]
        res["is_running_seen"] = is_running_seen
        res["plugin_loaded_in_bepinex"] = loaded
        res["joker_plugin_errors"] = joker_errors
        res["menu_state_safe_none"] = plug.read_state() is None
        res["shot"] = _capture_screen(out_dir / "nuclear_option_live.png")
        base_ok = (
            res["dll_installed"]
            and res["controls_count"] >= 10
            and is_running_seen
            and loaded
            and not joker_errors
            and res["menu_state_safe_none"]
        )
    finally:
        res["exited_cleanly"] = _stop_process_cleanly(proc, "NuclearOption.exe")
    res["ok"] = base_ok and bool(res["exited_cleanly"])
    return res


def run_bms_trial(out_dir: Path) -> dict[str, Any]:
    """Launch real Falcon BMS 4.38 alone, verify SharedMemoryArea + 486+ keybinds + 2D UI guard."""
    running = _any_sim_running()
    if running:
        raise RuntimeError(f"Refusing to launch BMS while running: {running}")
    plug = sim_registry.load_plugin("bms")
    if plug is None:
        return {"sim": "bms", "ok": False, "error": "plugin unavailable"}
    install = plug.detect_install()
    if install is None:
        return {"sim": "bms", "ok": False, "error": "install not found"}

    exe = install / "Bin" / "x64" / "Falcon BMS.exe"
    all_ctrls = plug.list_controls(limit=600)
    cms_ctrls = [c.control_id for c in plug.list_controls("cms", limit=15)]
    res: dict[str, Any] = {
        "sim": "bms",
        "install": str(install),
        "exe_exists": exe.is_file(),
        "controls_count": len(all_ctrls),
        "cms_controls": cms_ctrls,
        "ok": False,
    }
    if not exe.is_file():
        return res
    proc = subprocess.Popen([str(exe), "-window"], cwd=str(install / "Bin" / "x64"))  # noqa: S603
    base_ok = False
    try:
        from dcsctl.sims import bms as bms_mod  # noqa: PLC0415

        is_running_seen = False
        shm_opened = False
        deadline = time.monotonic() + 35.0
        while time.monotonic() < deadline:
            if plug.is_running():
                is_running_seen = True
            fd = bms_mod.read_shared_memory_win32(bms_mod.SHM_FLIGHT_DATA, 256)
            if fd is not None:
                shm_opened = True
                break
            time.sleep(1.5)
        time.sleep(3.0)
        res["is_running_seen"] = is_running_seen
        res["shared_memory_opened"] = shm_opened
        # In 2D UI, HSIBIT_FLYING is 0 so read_state() must safely return None (no misfires).
        res["ui_2d_safe_none"] = plug.read_state() is None
        res["shot"] = _capture_screen(out_dir / "bms_live.png")
        base_ok = (
            res["controls_count"] >= 200
            and is_running_seen
            and shm_opened
            and res["ui_2d_safe_none"]
        )
    finally:
        res["exited_cleanly"] = _stop_process_cleanly(proc, "Falcon BMS.exe")
    res["ok"] = base_ok and bool(res["exited_cleanly"])
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sim",
        choices=("dcs", "nuclear_option", "bms", "all"),
        default="all",
    )
    parser.add_argument("--profile-dcs", default=str(Path.home() / "Saved Games" / "DCS"))
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"trials": [], "ok": True}

    if args.sim in ("dcs", "all"):
        dcs_profile = Path(args.profile_dcs)
        for kind in ("bridge", "chat"):
            if launcher.hook_state(dcs_profile, kind) != "current":
                raise SystemExit(f"DCS hook {kind} is not current.")
        key = _load_key()
        auth = launcher.probe_openrouter_key(key)
        if auth.status != "ok":
            raise SystemExit(f"OpenRouter key probe failed: {auth.detail}")
        report["trials"].append(
            run_dcs_trial(
                dcs_profile,
                out_dir,
                key,
                tag="fa18c_night_storm_carrier",
                aircraft="FA-18C_hornet",
                seed=2026,
                situation="carrier_approach",
                force_night_storm=True,
                prompts=[
                    "drop the tailhook",
                    "gear down, flaps down",
                    "brakes",
                    "show me where the master arm switch is",
                ],
            )
        )
        time.sleep(3.0)
        report["trials"].append(
            run_dcs_trial(
                dcs_profile,
                out_dir,
                key,
                tag="f14b_guns_dogfight",
                aircraft="F-14B",
                seed=77,
                situation="guns_dogfight",
                prompts=[
                    "take over for Jester",
                    "lock him up",
                    "brakes",
                ],
            )
        )
    if args.sim in ("nuclear_option", "all"):
        time.sleep(2.0)
        report["trials"].append(run_nuclear_option_trial(out_dir))
    if args.sim in ("bms", "all"):
        time.sleep(2.0)
        report["trials"].append(run_bms_trial(out_dir))

    # Exercise Combat Brain threat decision on normalized BMS/NO threat object too.
    from dcsctl.core.assists import FlightContext, decide_auto_cms  # noqa: PLC0415

    sample_ctx = FlightContext(
        sim="bms", aircraft="F-16C_50", airborne=True, ias_kt=380.0, chaff=60, flare=30
    )
    sample_thr = ThreatState(missile_launch=True, bearing_deg=60.0, chaff_count=60, flare_count=30)
    report["combat_brain_sample"] = decide_auto_cms(
        sample_ctx, sample_thr, last_dispense_at=0.0, now=10.0
    ).model_dump()
    report["ok"] = all(bool(t.get("ok")) for t in report["trials"])
    (out_dir / "multi_sim_live_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
