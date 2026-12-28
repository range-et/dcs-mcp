# SPDX-License-Identifier: GPL-3.0-or-later
"""Unified multi-sim closed-loop runner for Waypoint PID, Auto-Dodge, and Radar Grid solvers."""

from __future__ import annotations

import contextlib
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dcsctl.adapters import (
    auto_cms,
    dcs_runtime,
    dcs_tools,
    flight_engineer,
    sim_registry,
    tactical,
    world_state,
)
from dcsctl.core.aircraft_modules import capabilities_for_aircraft
from dcsctl.core.assists import FlightContext, parse_dcs_flight_context
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.guided_coach import list_coach_procedures
from dcsctl.core.solvers import (
    FlightControlCommand,
    Kinematics3D,
    PidState,
    RadarGridState,
    WaypointTarget,
    step_auto_dodge,
    step_radar_grid_search,
    step_waypoint_pid,
)
from dcsctl.core.tactical import compute_radar_plan

_M_TO_FT = 3.28084
_MPS_TO_KT = 1.943844
_MPS_TO_FPM = 196.8504


def _opt_float(status: dict[str, str], key: str) -> float | None:
    raw = status.get(key, "").strip()
    if not raw:
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def extract_dcs_kinematics(status: dict[str, str], ctx: FlightContext) -> Kinematics3D:
    """Convert raw DCS bridge status.txt keys into normalized Kinematics3D."""
    x_m = _opt_float(status, "flight.self.Position.x") or 0.0
    z_m = _opt_float(status, "flight.self.Position.z") or 0.0
    msl_m = _opt_float(status, "flight.altitude_msl_m")
    agl_m = _opt_float(status, "flight.altitude_agl_m")
    hdg_rad = _opt_float(status, "flight.self.Heading")
    pitch_rad = _opt_float(status, "flight.self.Pitch")
    bank_rad = _opt_float(status, "flight.self.Bank")
    ias_mps = _opt_float(status, "flight.ias_mps")
    vsi_mps = _opt_float(status, "flight.vertical_speed_mps")
    heading_deg = (
        (math.degrees(hdg_rad) % 360.0)
        if hdg_rad is not None
        else (ctx.heading_deg if ctx.heading_deg is not None else 0.0)
    )
    pitch_deg = math.degrees(pitch_rad) if pitch_rad is not None else 0.0
    bank_deg = math.degrees(bank_rad) if bank_rad is not None else 0.0
    ias_kt = (
        ias_mps * _MPS_TO_KT
        if ias_mps is not None
        else (ctx.ias_kt if ctx.ias_kt is not None else 250.0)
    )
    aoa_deg = ctx.aoa_deg if ctx.aoa_deg is not None else 0.0
    return Kinematics3D(
        x_m=x_m,
        z_m=z_m,
        altitude_msl_ft=(msl_m * _M_TO_FT) if msl_m is not None else (ctx.altitude_agl_ft or 0.0),
        altitude_agl_ft=(agl_m * _M_TO_FT) if agl_m is not None else ctx.altitude_agl_ft,
        heading_deg=heading_deg,
        pitch_deg=pitch_deg,
        bank_deg=bank_deg,
        ias_kt=ias_kt,
        vertical_speed_fpm=(
            vsi_mps * _MPS_TO_FPM if vsi_mps is not None else (ctx.vertical_speed_fpm or 0.0)
        ),
        aoa_deg=aoa_deg,
        airborne=ctx.airborne,
    )


def extract_context_kinematics(ctx: FlightContext) -> Kinematics3D:
    """Build normalized Kinematics3D from any sim's FlightContext (BMS / Nuclear Option)."""
    return Kinematics3D(
        altitude_msl_ft=ctx.altitude_agl_ft if ctx.altitude_agl_ft is not None else 0.0,
        altitude_agl_ft=ctx.altitude_agl_ft,
        heading_deg=ctx.heading_deg if ctx.heading_deg is not None else 0.0,
        ias_kt=ctx.ias_kt if ctx.ias_kt is not None else 250.0,
        vertical_speed_fpm=ctx.vertical_speed_fpm if ctx.vertical_speed_fpm is not None else 0.0,
        aoa_deg=ctx.aoa_deg if ctx.aoa_deg is not None else 0.0,
        airborne=ctx.airborne,
    )


@dataclass(frozen=True)
class DcsAxisMap:
    roll_id: str = ""
    pitch_id: str = ""
    throttle_id: str = ""


_NON_PRIMARY_AXIS = ("trim", "friction", "camera", "tdc", "radar", "left", "right", "view", "zoom")


def resolve_dcs_axes(profile: Path, aircraft: str) -> DcsAxisMap:
    """Resolve installed Roll, Pitch, and Throttle axis command IDs for a DCS aircraft."""
    tools = [t for t in dcs_tools.commands(profile, aircraft) if t.interface == "axis"]

    def _find(needles: tuple[str, ...]) -> str:
        for needle in needles:
            for t in tools:
                if t.label.strip().lower() == needle:
                    return dcs_tools.command_id(t)
        for needle in needles:
            for t in tools:
                lbl = t.label.strip().lower()
                if needle in lbl and not any(bad in lbl for bad in _NON_PRIMARY_AXIS):
                    return dcs_tools.command_id(t)
        return ""

    return DcsAxisMap(
        roll_id=_find(("roll", "aileron")),
        pitch_id=_find(("pitch", "elevator")),
        throttle_id=_find(("throttle both", "throttle", "thrust")),
    )


def apply_dcs_control_command(  # noqa: PLR0913 - explicit DCS axis dispatch args
    settings: ChatSettings,
    aircraft: str,
    session: str,
    axes: DcsAxisMap,
    cmd: FlightControlCommand,
    *,
    stop: threading.Event,
    send_throttle: bool = True,
) -> list[str]:
    """Translate a sim-agnostic FlightControlCommand into bounded DCS axis commands."""
    sent: list[str] = []
    if axes.roll_id:
        dcs_tools.execute(settings, axes.roll_id, float(cmd.roll_cmd), aircraft, session, stop)
        sent.append(f"roll={cmd.roll_cmd:+.2f}")
    if axes.pitch_id:
        # DCS Pitch axis (iCommandPlanePitch 2001): positive pulls stick back (nose UP).
        dcs_pitch = max(-1.0, min(1.0, float(cmd.pitch_cmd)))
        dcs_tools.execute(settings, axes.pitch_id, dcs_pitch, aircraft, session, stop)
        sent.append(f"pitch={dcs_pitch:+.2f}")
    if send_throttle and axes.throttle_id:
        # DCS Throttle axis: +1.0 = idle, -1.0 = max AB.
        dcs_thr = max(-1.0, min(1.0, 1.0 - 2.0 * float(cmd.throttle_cmd)))
        dcs_tools.execute(settings, axes.throttle_id, dcs_thr, aircraft, session, stop)
        sent.append(f"thr={dcs_thr:+.2f}")
    return sent


def neutral_dcs_stick(
    settings: ChatSettings,
    aircraft: str,
    session: str,
    axes: DcsAxisMap,
    stop: threading.Event,
) -> None:
    """Center DCS Roll and Pitch axes cleanly even if the caller's stop event is already set."""
    _ = stop
    clean_stop = threading.Event()
    for cid in (axes.roll_id, axes.pitch_id):
        if cid:
            with contextlib.suppress(DcsctlError, OSError, ValueError):
                dcs_tools.execute(settings, cid, 0.0, aircraft, session, clean_stop)


def _missing_waypoint_telemetry(status: dict[str, str], ctx: FlightContext) -> tuple[str, ...]:
    missing: list[str] = []
    if _opt_float(status, "flight.self.Position.x") is None:
        missing.append("position.x")
    if _opt_float(status, "flight.self.Position.z") is None:
        missing.append("position.z")
    if _opt_float(status, "flight.ias_mps") is None and ctx.ias_kt is None:
        missing.append("ias")
    if _opt_float(status, "flight.self.Heading") is None and ctx.heading_deg is None:
        missing.append("heading")
    return tuple(missing)


def run_dcs_waypoint_loop(  # noqa: PLR0913 - explicit bounded flight solver loop parameters
    settings: ChatSettings,
    aircraft: str,
    session: str,
    target: WaypointTarget,
    stop: threading.Event,
    *,
    ticks: int = 22,
    dt_s: float = 0.2,
) -> dict[str, Any]:
    """Run closed-loop Auto-Dodge + 3D Waypoint PID in live DCS and return physical metrics."""
    profile, axes, state = (
        Path(settings.dcs_dir),
        resolve_dcs_axes(Path(settings.dcs_dir), aircraft),
        PidState(),
    )
    if not axes.roll_id or not axes.pitch_id:
        raise DcsctlError(
            f"Missing required DCS steering axes for {aircraft} "
            f"(roll={bool(axes.roll_id)}, pitch={bool(axes.pitch_id)})."
        )
    history: list[dict[str, Any]] = []
    start_dist = end_dist = start_hdg_err = end_hdg_err = 0.0
    dodged, cms_fired = False, 0
    prev_now: float | None = None
    last_thr: float | None = None
    wait_s = max(0.0, float(dt_s))
    try:
        for idx in range(max(1, ticks)):
            if stop.is_set():
                break
            st = dcs_runtime.bridge_status(profile)
            ctx, threat = parse_dcs_flight_context(st)
            missing = _missing_waypoint_telemetry(st, ctx)
            if missing:
                raise DcsctlError(
                    f"Missing live DCS telemetry for waypoint steering: {', '.join(missing)}."
                )
            threat, _ = world_state.read_dcs_shot_threat(profile, st, threat)
            kin = extract_dcs_kinematics(st, ctx)
            now = time.monotonic()
            actual_dt = (
                max(0.05, wait_s) if prev_now is None else max(0.05, min(3.0, now - prev_now))
            )
            prev_now = now
            dodge_cmd, cms_dec, state = step_auto_dodge(ctx, kin, threat, state, now)
            if cms_dec.action != "none" and settings.auto_countermeasures:
                picks = auto_cms.pick_dcs_cms_commands(profile, aircraft, cms_dec.action, threat)
                for cid, _lbl in picks:
                    dcs_tools.execute(settings, cid, None, aircraft, session, stop)
                    cms_fired += 1
            if dodge_cmd is not None:
                cmd = dodge_cmd
                dodged = True
            else:
                cmd, state = step_waypoint_pid(kin, target, state, dt_s=actual_dt)
            need_thr = last_thr is None or abs(cmd.throttle_cmd - last_thr) >= 0.06
            apply_dcs_control_command(
                settings, aircraft, session, axes, cmd, stop=stop, send_throttle=need_thr
            )
            if need_thr:
                last_thr = cmd.throttle_cmd
            hdg_err = ((cmd.desired_heading_deg - kin.heading_deg + 540.0) % 360.0) - 180.0
            wp_dist = round(math.hypot(target.x_m - kin.x_m, target.z_m - kin.z_m) / 1852.0, 2)
            if idx == 0:
                start_dist = wp_dist
                start_hdg_err = abs(hdg_err)
            end_dist = wp_dist
            end_hdg_err = abs(hdg_err)
            history.append(
                {
                    "tick": idx,
                    "hdg": round(kin.heading_deg, 1),
                    "des_hdg": cmd.desired_heading_deg,
                    "bank": round(kin.bank_deg, 1),
                    "pitch": round(kin.pitch_deg, 1),
                    "alt_ft": round(kin.altitude_msl_ft),
                    "ias_kt": round(kin.ias_kt),
                    "dist_nm": wp_dist,
                    "reason": cmd.reason,
                }
            )
            if cmd.arrived or stop.wait(wait_s):
                break
    finally:
        neutral_dcs_stick(settings, aircraft, session, axes, stop)
    return {
        "aircraft": aircraft,
        "axes": {
            "roll": bool(axes.roll_id),
            "pitch": bool(axes.pitch_id),
            "thr": bool(axes.throttle_id),
        },
        "ticks": len(history),
        "start_dist_nm": start_dist,
        "end_dist_nm": end_dist,
        "start_hdg_err_deg": round(start_hdg_err, 1),
        "end_hdg_err_deg": round(end_hdg_err, 1),
        "dodged": dodged,
        "cms_fired": cms_fired,
        "arrived": bool(history and history[-1]["reason"] == "arrived"),
        "samples": history[-4:],
    }


def _read_dcs_lock_state(profile: Path, aircraft: str, session: str) -> bool:
    if aircraft != "FA-18C_hornet":
        return False
    return (
        world_state.get_world_engine()
        .read_dcs_bios_values(profile, aircraft, session, ("LS_LOCK",))
        .get("LS_LOCK")
        == 1
    )


def run_dcs_radar_grid_lock(  # noqa: PLR0913 - explicit radar search loop args
    settings: ChatSettings,
    aircraft: str,
    session: str,
    stop: threading.Event,
    *,
    max_attempts: int = 4,
    target_index: int = 0,
) -> dict[str, Any]:
    """Run closed-loop sim-invariant radar parameter grid search in live DCS."""
    profile = Path(settings.dcs_dir)
    caps = capabilities_for_aircraft(aircraft)
    has_aa_radar = caps.aa_radar != "none"
    grid = RadarGridState(target_index=target_index)
    trace: list[dict[str, Any]] = []
    attempts = max(1, max_attempts)
    for _ in range(attempts):
        if stop.is_set():
            break
        st = dcs_runtime.bridge_status(profile)
        locked = _read_dcs_lock_state(profile, aircraft, session)
        snap = tactical.fetch_tactical_snapshot(profile)
        ctx, _ = parse_dcs_flight_context(st)
        kin = extract_dcs_kinematics(st, ctx)
        plan = compute_radar_plan(
            snap, kin.x_m, kin.z_m, kin.heading_deg, kin.altitude_msl_ft, target_index
        )
        action, grid = step_radar_grid_search(plan, grid, locked=locked, has_aa_radar=has_aa_radar)
        trace.append({"action": action, "plan_summary": plan.get("summary", "")})
        act = str(action.get("action", ""))
        if act in ("locked", "no_radar", "exhausted", "search_sweep", "turn_to_gimbal"):
            break
        flight_engineer.handle_checklist_tool(
            settings,
            {
                "action": "start",
                "procedure": "aa_lock",
                "coach_mode": "auto",
                "target_index": target_index,
                "elev_pulses": action.get("elev_pulses", 0),
            },
            stop,
        )
        if stop.wait(1.2):
            break
    if not grid.locked and grid.attempt > 0 and _read_dcs_lock_state(profile, aircraft, session):
        grid = grid.model_copy(update={"locked": True, "diagnosis": "Target locked."})
    return {
        "aircraft": aircraft,
        "has_aa_radar": has_aa_radar,
        "locked": grid.locked,
        "attempts": grid.attempt,
        "tried_cells": list(grid.tried_cells),
        "diagnosis": grid.diagnosis,
        "trace": trace,
    }


def audit_aircraft_capabilities(
    profile: Path, aircraft: str, *, sim: str = "dcs"
) -> dict[str, Any]:
    """Audit available controls, flight axes, CMS binds, and checklists for one aircraft/sim."""
    procs = list_coach_procedures(aircraft, sim)
    if sim != "dcs":
        plugin = sim_registry.load_plugin(sim)  # type: ignore[arg-type]
        ctrls = plugin.list_controls("", limit=500) if plugin is not None else []
        return {
            "sim": sim,
            "aircraft": aircraft,
            "total_controls": len(ctrls),
            "checklists": [str(p["procedure_id"]) for p in procs],
            "has_cms": any(
                "cms" in c.label.lower()
                or "countermeasure" in c.label.lower()
                or "chaff" in c.label.lower()
                for c in ctrls
            ),
            "has_radar": any("radar" in c.label.lower() or "tms" in c.label.lower() for c in ctrls),
            "has_gear": any("gear" in c.label.lower() for c in ctrls),
        }
    tools = dcs_tools.commands(profile, aircraft)
    axes = resolve_dcs_axes(profile, aircraft)
    cms_cmds = auto_cms.pick_dcs_cms_commands(profile, aircraft, "both")
    caps = capabilities_for_aircraft(aircraft)
    return {
        "sim": "dcs",
        "aircraft": aircraft,
        "total_controls": len(tools),
        "axes": {
            "roll": bool(axes.roll_id),
            "pitch": bool(axes.pitch_id),
            "thr": bool(axes.throttle_id),
        },
        "aa_radar": caps.aa_radar,
        "ag_capable": caps.ag_capable,
        "has_tgp": caps.has_tgp,
        "has_cms_bind": bool(cms_cmds),
        "checklists": [str(p["procedure_id"]) for p in procs],
    }


def step_optional_sim_dodge(
    settings: ChatSettings, sim: str, *, state: PidState | None = None
) -> dict[str, Any]:
    """Run one unified Auto-Dodge + Auto-CMS evaluation tick on Falcon BMS or Nuclear Option."""
    plugin = sim_registry.load_plugin(sim)  # type: ignore[arg-type]
    live = plugin.read_state() if plugin is not None else None
    if plugin is None or live is None:
        return {"sim": sim, "online": False}
    ctx, threat = live
    kin = extract_context_kinematics(ctx)
    dodge_cmd, cms_dec, next_state = step_auto_dodge(
        ctx, kin, threat, state if state is not None else PidState(), time.monotonic()
    )
    dispensed = ""
    if cms_dec.action != "none" and settings.commands_enabled and settings.auto_countermeasures:
        try:
            dispensed = plugin.dispense_cms(cms_dec.action, threat)
        except (DcsctlError, OSError, ValueError) as exc:
            dispensed = f"err:{exc}"
    return {
        "sim": sim,
        "online": True,
        "aircraft": ctx.aircraft,
        "airborne": ctx.airborne,
        "cms_action": cms_dec.action,
        "dispensed": dispensed,
        "dodge": None if dodge_cmd is None else dodge_cmd.model_dump(mode="json"),
        "state": next_state.model_dump(mode="json"),
    }
