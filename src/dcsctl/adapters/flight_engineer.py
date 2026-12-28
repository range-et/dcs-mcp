# SPDX-License-Identifier: GPL-3.0-or-later
"""Modular Flight Engineer co-pilot assist and one-phrase power-mode executor."""

from __future__ import annotations

import math
import re
import threading
import time
from pathlib import Path
from typing import Any

from dcsctl.adapters import (
    auto_cms,
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    highlight,
    sim_registry,
    world_state,
)
from dcsctl.core.aircraft_modules import capabilities_for_aircraft
from dcsctl.core.assists import FlightContext, SimId, parse_dcs_flight_state
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.flight_engineer import (
    EngineAssistDecision,
    EngineAssistProfile,
    PowerStep,
    decide_engine_assist,
    plan_power_mode,
)
from dcsctl.core.guided_coach import (
    CoachSession,
    CoachStep,
    build_coach_session,
    check_coach_step_done,
)
from dcsctl.core.semantic_guard import check_command_semantics, is_destructive_request
from dcsctl.core.tactical import compute_radar_plan

_GENERIC_QUERY_TOKENS = frozenset({"control", "mode", "switch", "both", "auto"})
_power_lock = threading.Lock()
_toggled_autothrottle: set[tuple[str, str]] = set()


def _is_autothrottle_toggled(key: tuple[str, str]) -> bool:
    with _power_lock:
        return key in _toggled_autothrottle


def _mark_autothrottle_toggled(key: tuple[str, str]) -> None:
    with _power_lock:
        if len(_toggled_autothrottle) >= 64:
            _toggled_autothrottle.clear()
        _toggled_autothrottle.add(key)


def _clear_autothrottle_toggle(key: tuple[str, str]) -> None:
    with _power_lock:
        _toggled_autothrottle.discard(key)


def _match_step_tool(profile: Path, aircraft: str, step: PowerStep) -> tuple[str, str] | None:
    tools = [
        t
        for t in dcs_tools.commands(profile, aircraft)
        if not t.unavailable
        and not is_destructive_request("", t.label)
        and "lock" not in t.label.lower()
    ]
    if isinstance(step.value, float):
        typed = [t for t in tools if t.interface == "axis"]
        if typed:
            tools = typed
    elif isinstance(step.value, int) and not isinstance(step.value, bool):
        typed = [t for t in tools if t.interface == "set_state"]
        if typed:
            tools = typed
    q_low = step.control_query.lower()
    for tool in tools:
        if tool.label.lower() == q_low:
            return dcs_tools.command_id(tool), tool.label
    for tool in tools:
        if dcs_tools.matches(tool.label, step.control_query):
            return dcs_tools.command_id(tool), tool.label
    key_tokens = [tok for tok in q_low.split() if tok not in _GENERIC_QUERY_TOKENS]
    ranked = dcs_tools.rank_commands(tools, step.control_query)
    if ranked and key_tokens and any(tok in ranked[0].label.lower() for tok in key_tokens):
        return dcs_tools.command_id(ranked[0]), ranked[0].label
    return None


def _select_bms_control(
    mode: str, ac: str, bound_ids: set[str], bms_key: tuple[str, str]
) -> tuple[str, bool, str]:
    res: tuple[str, bool, str]
    if mode == "approach":
        if "18" not in ac or "simf18throttleatc" not in bound_ids:
            res = (
                "",
                False,
                f"Falcon BMS {ac} has no bound approach auto-throttle control; "
                "adjust throttle manually.",
            )
        elif _is_autothrottle_toggled(bms_key):
            res = (
                "",
                False,
                f"Falcon BMS {ac} approach auto-throttle toggle was already sent this session "
                "(state unobservable; verify HUD/cockpit cue or change throttle mode first).",
            )
        else:
            res = ("SimF18ThrottleATC", True, "")
    elif mode == "combat" and "afabfull" in bound_ids:
        res = ("AFABFull", True, "")
    elif mode == "idle" and "afidle" in bound_ids:
        res = ("AFIdle", True, "")
    elif mode in ("combat", "takeoff", "climb", "max_continuous"):
        res = ("AFCoarseThrottleUp", False, "")
    else:
        res = ("AFCoarseThrottleDown", False, "")
    return res


def _execute_bms_power_mode(settings: ChatSettings, mode: str) -> str | None:
    active = sim_registry.active_optional_sim(("bms",)) if "bms" in settings.enabled_sims else None
    if active is None:
        return None
    plugin, ctx, _ = active
    ac = ctx.aircraft or "F-16C_50"
    plan = plan_power_mode(ac, mode)
    if not plan.steps:
        return plan.summary
    bound_ids = {c.identifier.lower() for c in plugin.list_controls("", limit=2000) if c.bindings}
    bms_session = ctx.session or "bms-live"
    bms_key = ("bms", f"{ac}:{bms_session}")
    cb, exact, early_msg = _select_bms_control(plan.mode, ac, bound_ids, bms_key)
    if early_msg:
        return early_msg
    out = sim_registry.execute_sim_control(
        f"sim:bms:{cb}",
        settings.enabled_sims,
        aircraft=ctx.aircraft or plugin.display_name,
        session=bms_session,
        user_text="",
    )
    if cb == "SimF18ThrottleATC":
        _mark_autothrottle_toggled(bms_key)
        return (
            f"Falcon BMS {ac} approach auto-throttle toggled "
            f"(toggle-only; verify HUD/cockpit cue). Applied: {out}."
        )
    _clear_autothrottle_toggle(bms_key)
    if exact:
        return f"{plan.summary} Applied: {out}."
    direction = "up" if cb == "AFCoarseThrottleUp" else "down"
    return (
        f"Falcon BMS coarse throttle step {direction} (relative; adjust lever for exact "
        f"{plan.mode} setting). Applied: {out}."
    )


def _apply_dcs_power_steps(
    settings: ChatSettings,
    profile: Path,
    state: dict[str, str],
    plan: Any,
    stop: threading.Event,
) -> str:
    aircraft, session = state["aircraft"], state["session"]
    ordered = len(plan.steps) > 1 and capabilities_for_aircraft(aircraft).is_warbird
    toggle_key = ("dcs", f"{aircraft}:{session}")
    applied: list[str] = []
    aborted_at = ""
    for step in plan.steps:
        if stop.is_set():
            raise InterruptedError("Command cancelled.")
        if step.note == "toggle_autothrottle" and _is_autothrottle_toggled(toggle_key):
            return (
                f"{aircraft} approach auto-throttle toggle was already sent this session "
                "(state unobservable; verify HUD/cockpit cue or change throttle mode first)."
            )
        matched = _match_step_tool(profile, aircraft, step)
        if matched is None:
            if ordered:
                aborted_at = step.control_query
                break
            continue
        cid, label = matched
        try:
            dcs_tools.execute(settings, cid, step.value, aircraft, session, stop, user_text="")
            applied.append(label)
            if step.note == "toggle_autothrottle":
                _mark_autothrottle_toggled(toggle_key)
        except (DcsctlError, OSError, ValueError):
            if ordered:
                aborted_at = label
                break
            continue
    if aborted_at:
        done = f" Applied before stopping: {', '.join(applied)}." if applied else ""
        return (
            f"{plan.summary} Incomplete: stopped at '{aborted_at}' to preserve engine-safe "
            f"order.{done}"
        )
    if not applied:
        return f"{plan.summary} (No matching writable controls in live catalogue.)"
    if plan.mode in ("combat", "takeoff", "climb", "max_continuous", "cruise", "idle"):
        _clear_autothrottle_toggle(toggle_key)
    return f"{plan.summary} Applied: {', '.join(applied)}."


def execute_power_mode(
    settings: ChatSettings,
    mode: str,
    stop: threading.Event,
) -> str:
    """Apply an aircraft-agnostic one-phrase power preset to the live cockpit."""
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    if "dcs" not in settings.enabled_sims:
        bms_out = _execute_bms_power_mode(settings, mode)
        if bms_out is not None:
            return bms_out
        raise InvalidInputError("No enabled DCS or Falcon BMS live session is available.")
    profile = Path(settings.dcs_dir) if settings.dcs_dir.strip() else Path(".")
    try:
        state = dcs_tools.identity(profile)
    except DcsctlError:
        bms_out = _execute_bms_power_mode(settings, mode)
        if bms_out is not None:
            return bms_out
        raise
    plan = plan_power_mode(state["aircraft"], mode)
    if not plan.steps:
        return plan.summary
    return _apply_dcs_power_steps(settings, profile, state, plan, stop)


class FlightEngineerController:
    """Modular background Flight Engineer loop (active for DCS/BMS; skipped for Nuclear Option)."""

    def __init__(self, profile: EngineAssistProfile | None = None) -> None:
        self._lock = threading.Lock()
        self._profile = profile or EngineAssistProfile()
        self._last_alert_at: dict[str, float] = {}
        self._session = ""

    def reset(self) -> None:
        with self._lock:
            self._last_alert_at.clear()
            self._session = ""

    def step(
        self,
        settings: ChatSettings,
        stop: threading.Event,
        *,
        now: float | None = None,
        wall_now: float | None = None,
    ) -> EngineAssistDecision | None:
        """Evaluate live engine/energy telemetry once and actuate radiators or emit RIO advisory."""
        if stop.is_set() or not settings.auto_engine_management or not settings.commands_enabled:
            return None
        ts = time.monotonic() if now is None else now
        active = sim_registry.resolve_active_flight_state(
            settings, lambda d, t: auto_cms.read_dcs_state(d, now=t), wall_now=wall_now
        )
        if active is None:
            return None
        ctx = active[1]
        key = f"{ctx.sim}:{ctx.session}"
        with self._lock:
            if key != self._session:
                self._last_alert_at.clear()
                self._session = key
            last = self._last_alert_at.get(key, -1e9)
        decision = decide_engine_assist(
            ctx,
            last_alert_at=last,
            now=ts,
            enabled=True,
            profile=self._profile,
        )
        if decision.action == "none":
            return None
        if decision.action == "radiators_open" and ctx.sim == "dcs":
            try:
                out = execute_power_mode(settings, "radiators_open", stop)
            except InterruptedError:
                return None
            except (DcsctlError, OSError, ValueError):
                out = ""
            if "Applied:" not in out:
                callout = decision.callout.replace("opening radiators", "open radiators manually")
                decision = EngineAssistDecision(
                    action="advisory",
                    callout=callout,
                    reason=decision.reason,
                )
        with self._lock:
            self._last_alert_at[key] = ts
        return decision


def _resolve_active_target(
    settings: ChatSettings, arguments: dict[str, Any], *, pin_live: bool = True
) -> tuple[str, str, str]:
    raw_ac = arguments.get("aircraft", "")
    dcs_dir = str(settings.dcs_dir).strip()
    enabled = settings.enabled_sims
    if dcs_dir and "dcs" in enabled:
        st = dcs_runtime.fresh_bridge_status(Path(dcs_dir), 5.0)
        if st and st.get("aircraft") and st.get("session"):
            live_ac = st["aircraft"].strip()
            ac = live_ac if pin_live else world_state._strip_aircraft_arg(raw_ac, live_ac, "dcs")
            return "dcs", ac, st["session"].strip()
    opt = sim_registry.active_optional_sim(enabled)
    if opt is not None:
        plugin, ctx, _ = opt
        live_ac = ctx.aircraft or plugin.display_name
        ac = (
            live_ac if pin_live else world_state._strip_aircraft_arg(raw_ac, live_ac, plugin.sim_id)
        )
        return plugin.sim_id, ac, ctx.session
    return "dcs", world_state._strip_aircraft_arg(raw_ac, "", "dcs"), ""


def _read_dcs_radar_plan(profile: Path, target_index: int) -> dict[str, object] | None:
    st = dcs_runtime.fresh_bridge_status(profile, 5.0)
    if not st:
        return None
    loaded = world_state._load_fresh_tactical_snapshot(profile, st)
    if loaded is None:
        return None
    snap, ox, oz, oh = loaded
    raw_alt = st.get("flight.altitude_msl_m") or st.get("flight.altitude_agl_m") or "0"
    try:
        alt_ft = float(raw_alt) * 3.28084
        if not math.isfinite(alt_ft):
            alt_ft = 0.0
    except ValueError:
        alt_ft = 0.0
    return compute_radar_plan(snap, ox, oz, oh, alt_ft, target_index)


_STEP_STOPWORDS = frozenset(
    {"the", "and", "for", "off", "mode", "modes", "switch", "button", "handle", "control", "toggle"}
)
_DIR_TOKENS = frozenset({"up", "dn", "down", "on", "off"})


def _dir_matches(req: str, ctoks: set[str]) -> bool:
    return bool({"dn", "down"} & ctoks) if req in ("dn", "down") else req in ctoks


def _norm_label(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _pick_dcs_step_tool(
    profile: Path,
    aircraft: str,
    query: str,
    *,
    want_value: bool = False,
    bios_field: str = "",
) -> tuple[Any | None, bool]:
    tools = [
        t
        for t in dcs_tools.commands(profile, aircraft)
        if (not t.unavailable or dcs_tools.gear_state(t) is not None)
        and not is_destructive_request("", t.label)
        and " else " not in t.label.lower()
    ]
    if bios_field:
        exact = next(
            (
                t
                for t in tools
                if getattr(t, "identifier", "") == bios_field
                and getattr(t, "interface", "") == "set_state"
            ),
            None,
        )
        if exact is not None:
            return exact, True
    if want_value:
        pool = [t for t in tools if getattr(t, "value_schema", "")] or tools
    else:
        pool = [t for t in tools if not getattr(t, "value_schema", "")]
    nq = _norm_label(query)
    if nq:
        exact_lbl = [t for t in pool if _norm_label(t.label) == nq]
        if not exact_lbl and nq == "radar on off":
            exact_lbl = [t for t in pool if _norm_label(t.label) == "radar"]
        if exact_lbl:
            exact_lbl.sort(key=lambda t: 0 if getattr(t, "interface", "") == "bind" else 1)
            return exact_lbl[0], False
    q_words = nq.split()
    q_toks = [tok for tok in q_words if len(tok) >= 3 and tok not in _STEP_STOPWORDS]
    if not q_toks:
        return None, False
    req_dirs = set(q_words) & _DIR_TOKENS
    need_hits = min(2, len(q_toks))
    ranked = dcs_tools.rank_commands(pool, query)
    for cand in ranked[:6]:
        if check_command_semantics(
            query, cand.label, getattr(cand, "interface", ""), None, aircraft
        ):
            continue
        ctoks = set(_norm_label(cand.label).split())
        if req_dirs and not all(_dir_matches(d, ctoks) for d in req_dirs):
            continue
        if sum(1 for tok in q_toks if tok in ctoks) >= need_hits:
            return cand, False
    return None, False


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
    tool, _ = _pick_dcs_step_tool(profile, coach.aircraft, f"{step.command_query} {direction}")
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


def _execute_checklist_step(  # noqa: PLR0913 - explicit checklist step execution params
    settings: ChatSettings,
    coach: CoachSession,
    step: CoachStep,
    radar_plan: dict[str, object] | None,
    stop: threading.Event,
    *,
    elev_override: int | None = None,
) -> str:
    query = step.command_query.strip()
    if not query:
        return ""
    profile = Path(settings.dcs_dir)
    if step.command_value == "auto_elev":
        pulses = (
            elev_override
            if elev_override is not None
            else (int(str(radar_plan.get("elev_pulses", 0))) if radar_plan else 0)
        )
        return _execute_elev_slew(settings, coach, step, pulses, stop)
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
    use_bios_target = bool(
        not step.command_value and step.bios_field and step.bios_target.isdigit()
    )
    want_val = step.command_value.isdigit()
    tool, matched_bios = _pick_dcs_step_tool(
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
    if step.control_query:
        highlight.auto_box_control(profile, coach.aircraft, step.control_query, highlight_id=1)
    return step.title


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
    if check_coach_step_done(step, bios_vals, ctx):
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
            settings, coach, step, radar_plan, stop, elev_override=elev_override
        )
    except (DcsctlError, OSError, ValueError):
        if not step.optional:
            raise
        return ""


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
    """Execute all remaining steps of a checklist automatically with telemetry skip & radar slew."""
    if not settings.commands_enabled:
        raise ValueError("Enable cockpit commands in Settings first.")
    dcs_dir = settings.dcs_dir.strip()
    if sim == "dcs" and not dcs_dir:
        raise ValueError("DCS Saved Games folder is not configured.")
    profile: Path | None = Path(dcs_dir) if dcs_dir else None
    ctrl = world_state.get_coach_controller()
    is_radar = coach.procedure_id in ("aa_lock", "lock_next_target", "bfm_dogfight")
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
        radar_plan = _read_dcs_radar_plan(profile, t_idx)
    done_notes: list[str] = []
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
        )
        if ran:
            done_notes.append(ran)
        if clear_coach:
            ctrl.advance_to(coach, step_idx + 1)
    if clear_coach:
        ctrl.cancel(profile, allow_highlight=bool(profile is not None))
    trail = " -> ".join(done_notes) if done_notes else "no controls required"
    extras = [
        str(radar_plan[k])
        for k in ("summary", "need_turn")
        if radar_plan is not None and str(radar_plan.get(k, "")).strip()
    ]
    suffix = f" {' '.join(extras)}" if extras else ""
    return f"Executed checklist {coach.title}: {trail}.{suffix}"


def handle_checklist_tool(
    settings: ChatSettings, arguments: dict[str, Any], stop: threading.Event
) -> str:
    """Unified LLM entry point for coach (click-to-proceed) and auto ('do it') checklists."""
    dcs_dir = settings.dcs_dir.strip()
    profile: Path | None = Path(dcs_dir) if dcs_dir else None
    action = str(arguments.get("action", "start")).strip().lower()
    sim, ac, sess = _resolve_active_target(settings, arguments, pin_live=action != "list")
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
    coach_mode = str(arguments.get("coach_mode", "coach")).strip().lower()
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
