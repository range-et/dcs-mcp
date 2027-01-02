# SPDX-License-Identifier: GPL-3.0-or-later
"""Unified guided/auto checklist runner with telemetry skip and radar solver handoff."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from dcsctl.adapters import (
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    highlight,
    sim_registry,
    world_state,
)
from dcsctl.assists import auto_radar, combat_profiles
from dcsctl.core.assists import FlightContext, SimId, parse_dcs_flight_state
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.guided_coach import (
    CoachSession,
    CoachStep,
    build_coach_session,
    check_coach_step_done,
)


def _execute_elev_slew(
    settings: ChatSettings,
    coach: CoachSession,
    step: CoachStep,
    pulses: int,
    stop: threading.Event,
) -> str:
    if pulses == 0:
        return ""
    profile = Path(settings.dcs_dir)
    direction = "Up" if pulses > 0 else "Down"
    tool, _ = combat_profiles._pick_dcs_step_tool(
        profile, coach.aircraft, f"{step.command_query} {direction}"
    )
    if tool is None:
        raise DcsctlError(
            f"Could not find installed radar elevation control for '{step.title}' "
            f"({step.command_query} {direction})."
        )
    count = min(3, abs(pulses))
    for _ in range(count):
        dcs_tools.execute(
            settings, dcs_tools.command_id(tool), None, coach.aircraft, coach.session, stop
        )
    return f"Elev {direction} x{count}"


def _resolve_weapon_step_query(
    profile: Path,
    aircraft: str,
    query: str,
    radar_plan: dict[str, object] | None = None,
) -> str:
    cprof = combat_profiles.combat_profile_for(aircraft)
    if cprof is None:
        return query
    wpn_queries = {slot.select_query for slot in cprof.weapons}
    if query not in wpn_queries:
        return query
    stores = combat_profiles._read_live_stores(profile)
    if not stores:
        return query
    active = radar_plan.get("active") if radar_plan else None
    rng = float(str(active.get("range_nm", 99.0))) if isinstance(active, dict) else 99.0
    return combat_profiles.select_best_weapon_query(cprof, stores, rng, fallback_query=query)


def _execute_special_step(  # noqa: PLR0913 - explicit checklist step dispatch params
    settings: ChatSettings,
    coach: CoachSession,
    step: CoachStep,
    query: str,
    *,
    radar_plan: dict[str, object] | None,
    stop: threading.Event,
    elev_override: int | None,
    target_index: int = 0,
    solver_notes: list[str] | None = None,
) -> str | None:
    cprof = combat_profiles.combat_profile_for(coach.aircraft)
    if step.command_value == "auto_elev":
        if (
            cprof is not None
            and elev_override is None
            and coach.procedure_id
            in (
                "aa_lock",
                "lock_next_target",
                "bfm_dogfight",
            )
        ):
            return ""
        pulses = (
            elev_override
            if elev_override is not None
            else (int(str(radar_plan.get("elev_pulses", 0))) if radar_plan else 0)
        )
        return _execute_elev_slew(settings, coach, step, pulses, stop)
    if (
        cprof is not None
        and coach.procedure_id in ("aa_lock", "lock_next_target", "bfm_dogfight")
        and query in cprof.lock_trigger_queries
    ):
        label, diag = auto_radar._run_closed_loop_radar_lock(
            settings,
            coach,
            Path(settings.dcs_dir),
            cprof,
            stop,
            target_index=target_index,
            initial_plan=radar_plan,
        )
        if diag and solver_notes is not None:
            solver_notes.append(diag)
        return label
    if query.startswith("jester:"):
        cockpit_ops.send_jester(settings, query[7:], stop)
        return step.title
    if query.startswith("sim:"):
        sim_registry.execute_sim_control(
            query,
            settings.enabled_sims,
            aircraft=coach.aircraft,
            session=coach.session,
            allow_destructive=False,
        )
        return step.title
    return None


def _execute_checklist_step(  # noqa: PLR0913 - explicit checklist step execution params
    settings: ChatSettings,
    coach: CoachSession,
    step: CoachStep,
    radar_plan: dict[str, object] | None,
    stop: threading.Event,
    *,
    elev_override: int | None = None,
    target_index: int = 0,
    solver_notes: list[str] | None = None,
) -> str:
    query = step.command_query.strip()
    if not query:
        return ""
    special = _execute_special_step(
        settings,
        coach,
        step,
        query,
        radar_plan=radar_plan,
        stop=stop,
        elev_override=elev_override,
        target_index=target_index,
        solver_notes=solver_notes,
    )
    if special is not None:
        return special
    profile = Path(settings.dcs_dir)
    orig_query = query
    query = _resolve_weapon_step_query(profile, coach.aircraft, query, radar_plan)
    use_bios_target = bool(
        not step.command_value and step.bios_field and step.bios_target.isdigit()
    )
    want_val = step.command_value.isdigit()
    tool, matched_bios = combat_profiles._pick_dcs_step_tool(
        profile,
        coach.aircraft,
        query,
        want_value=want_val,
        bios_field=step.bios_field if use_bios_target else "",
    )
    if tool is None:
        raise DcsctlError(
            f"Could not find installed control for checklist step '{step.title}' ({query})."
        )
    if matched_bios:
        val: int | None = int(step.bios_target)
    elif want_val and getattr(tool, "interface", "") == "set_state":
        val = int(step.command_value)
    else:
        val = None
    reps = max(1, min(2, int(step.repeat_count)))
    for _ in range(reps):
        dcs_tools.execute(
            settings, dcs_tools.command_id(tool), val, coach.aircraft, coach.session, stop
        )
    if coach.procedure_id == "lock_next_target" and "undesignate" in query.lower():
        stop.wait(0.25)
    if step.control_query:
        highlight.auto_box_control(profile, coach.aircraft, step.control_query, highlight_id=1)
    return query if query != orig_query else step.title


def _resolve_checklist_context(
    settings: ChatSettings, coach: CoachSession, sim: str, profile: Path | None
) -> FlightContext | None:
    if sim == "dcs" and profile is not None:
        st = dcs_runtime.fresh_bridge_status(profile, 5.0)
        if st and (not coach.session or st.get("session") == coach.session):
            return parse_dcs_flight_state(st)
    else:
        opt_sims: tuple[SimId, ...] = tuple(
            s for s in settings.enabled_sims if s == sim and s != "dcs"
        )
        opt = sim_registry.active_optional_sim(opt_sims) if opt_sims else None
        if opt is not None and (not coach.session or opt[1].session == coach.session):
            return opt[1]
    latest = world_state.get_world_engine().latest()
    if (
        latest is not None
        and latest.sim == sim
        and bool(coach.session)
        and latest.session == coach.session
    ):
        return latest.context
    return None


def _precheck_step(
    coach: CoachSession,
    step: CoachStep,
    bios_vals: dict[str, int],
    ctx: FlightContext | None,
) -> str | None:
    airborne_cleanup = step.flight_check in ("gear_up", "flaps_up") or (
        coach.procedure_id == "takeoff" and step.bios_field == "FLAP_SW" and step.bios_target == "2"
    )
    if ctx is not None and not ctx.airborne and airborne_cleanup:
        return f"{step.title} (after liftoff)"
    force_relock = coach.procedure_id in (
        "aa_lock",
        "lock_next_target",
        "bfm_dogfight",
    ) and step.bios_field in ("LS_LOCK", "RADAR_LOCK")
    if not force_relock and check_coach_step_done(step, bios_vals, ctx):
        return f"{step.title} (ok)"
    if (
        "salute" in step.command_query.lower()
        and ctx is not None
        and ctx.rpm_pct is not None
        and ctx.rpm_pct < 90.0
    ):
        raise ValueError("Spool throttles to MIL/AB (RPM >= 90%) before Pilot Salute.")
    return None


def _run_auto_step(  # noqa: PLR0913 - step runner helper for execute_checklist_auto
    settings: ChatSettings,
    coach: CoachSession,
    step: CoachStep,
    *,
    sim: str,
    profile: Path | None,
    radar_plan: dict[str, object] | None,
    stop: threading.Event,
    elev_override: int | None,
    target_index: int = 0,
    solver_notes: list[str] | None = None,
) -> str:
    ctx = _resolve_checklist_context(settings, coach, sim, profile)
    bios_vals = (
        world_state.get_world_engine().read_dcs_bios_values(
            profile, coach.aircraft, coach.session, (step.bios_field,)
        )
        if sim == "dcs" and profile is not None and step.bios_field and coach.session
        else {}
    )
    note = _precheck_step(coach, step, bios_vals, ctx)
    if note is not None:
        return note
    try:
        return _execute_checklist_step(
            settings,
            coach,
            step,
            radar_plan,
            stop,
            elev_override=elev_override,
            target_index=target_index,
            solver_notes=solver_notes,
        )
    except (DcsctlError, OSError, ValueError):
        if not step.optional:
            raise
        return ""


def _format_radar_extras(  # noqa: PLR0913 - explicit radar summary formatting inputs
    profile: Path | None,
    coach: CoachSession,
    radar_plan: dict[str, object] | None,
    solver_notes: list[str],
    trail: str,
    *,
    sim: str,
    is_radar: bool,
) -> str:
    extras = [
        str(radar_plan[k])
        for k in ("summary", "need_turn")
        if radar_plan is not None and str(radar_plan.get(k, "")).strip()
    ]
    for sn in solver_notes:
        if sn not in extras:
            extras.append(sn)
    cprof = combat_profiles.combat_profile_for(coach.aircraft)
    if (
        sim == "dcs"
        and is_radar
        and profile is not None
        and cprof is not None
        and cprof.lock_bios_fields
        and coach.session
    ):
        if combat_profiles.read_aircraft_lock_state(profile, coach.aircraft, coach.session):
            extras.insert(0, "LOCKED!")
        elif "TWS " in trail:
            extras.insert(
                0, "TWS multi-track active — tap Undesignate or say 'next bandit' to cycle L&S."
            )
        elif dcs_runtime.fresh_bridge_status(profile, 3.0) is not None:
            extras.append("No lock yet.")
    return f" {' '.join(extras)}" if extras else ""


def execute_checklist_auto(  # noqa: PLR0913 - explicit auto-checklist execution options
    settings: ChatSettings,
    coach: CoachSession,
    stop: threading.Event,
    *,
    sim: str = "dcs",
    clear_coach: bool = False,
    target_index: int | None = None,
    elev_override: int | None = None,
) -> str:
    """Execute remaining checklist steps automatically with telemetry skip & closed-loop radar."""
    if not settings.commands_enabled:
        raise ValueError("Enable cockpit commands in Settings first.")
    dcs_dir = settings.dcs_dir.strip()
    if sim == "dcs" and not dcs_dir:
        raise ValueError("DCS Saved Games folder is not configured.")
    profile: Path | None = Path(dcs_dir) if dcs_dir else None
    ctrl = world_state.get_coach_controller()
    is_radar = coach.procedure_id in ("aa_lock", "lock_next_target", "bfm_dogfight")
    t_idx = 0
    radar_plan: dict[str, object] | None = None
    if sim == "dcs" and is_radar and profile is not None:
        t_idx = (
            target_index
            if target_index is not None
            else (
                ctrl.next_target_index(coach.session)
                if coach.procedure_id == "lock_next_target"
                else 0
            )
        )
        radar_plan = combat_profiles._read_dcs_radar_plan(profile, t_idx)
    done_notes: list[str] = []
    solver_notes: list[str] = []
    for step_idx, step in enumerate(coach.steps[coach.current_index :], start=coach.current_index):
        if stop.is_set():
            raise InterruptedError("Command cancelled.")
        ran = _run_auto_step(
            settings,
            coach,
            step,
            sim=sim,
            profile=profile,
            radar_plan=radar_plan,
            stop=stop,
            elev_override=elev_override,
            target_index=t_idx,
            solver_notes=solver_notes,
        )
        if ran:
            done_notes.append(ran)
        if clear_coach:
            ctrl.advance_to(coach, step_idx + 1)
    if clear_coach:
        ctrl.cancel(profile, allow_highlight=bool(profile is not None))
    trail = " -> ".join(done_notes) if done_notes else "no controls required"
    suffix = _format_radar_extras(
        profile, coach, radar_plan, solver_notes, trail, sim=sim, is_radar=is_radar
    )
    return f"Executed checklist {coach.title}: {trail}.{suffix}"


def handle_checklist_tool(
    settings: ChatSettings, arguments: dict[str, Any], stop: threading.Event
) -> str:
    """Unified LLM entry point for coach (click-to-proceed) and auto ('do it') checklists."""
    dcs_dir = settings.dcs_dir.strip()
    profile: Path | None = Path(dcs_dir) if dcs_dir else None
    action = str(arguments.get("action", "start")).strip().lower()
    sim, ac, sess = combat_profiles._resolve_active_target(
        settings, arguments, pin_live=action != "list"
    )
    if action == "do_it":
        ctrl = world_state.get_coach_controller()
        cur = ctrl.active()
        if cur is None:
            return "No active guided coaching checklist to execute."
        eff_sim = getattr(cur, "sim", sim) or sim
        live_active = bool(sess) or (sim != "dcs" and bool(ac))
        if live_active and (
            eff_sim != sim or (sess and cur.session != sess) or (ac and cur.aircraft != ac)
        ):
            ctrl.cancel(
                profile, allow_highlight=bool(settings.commands_enabled and profile is not None)
            )
            return "Cleared stale checklist after simulator, aircraft, or mission change."
        return execute_checklist_auto(settings, cur, stop, sim=eff_sim, clear_coach=True)
    raw_mode = str(arguments.get("coach_mode") or "").strip().lower()
    coach_mode = raw_mode or ("coach" if settings.teaching_mode else "auto")
    if action == "start" and coach_mode == "auto":
        proc = str(arguments.get("procedure", "")).strip()
        if not proc:
            raise ValueError("coach_procedure start requires a procedure string.")
        coach = build_coach_session(ac, proc, sess, mode="auto", sim=sim)
        if coach is None:
            return f"No executable checklist for {ac!r} / {proc!r}."
        raw_ti = arguments.get("target_index")
        raw_ep = arguments.get("elev_pulses")
        t_idx = raw_ti if type(raw_ti) is int else None
        e_ov = raw_ep if type(raw_ep) is int else None
        return execute_checklist_auto(
            settings, coach, stop, sim=sim, target_index=t_idx, elev_override=e_ov
        )
    allow_hl = bool(settings.commands_enabled and profile is not None)
    return world_state.handle_coach_tool(
        profile, arguments, aircraft=ac, session=sess, sim=sim, allow_highlight=allow_hl
    )
