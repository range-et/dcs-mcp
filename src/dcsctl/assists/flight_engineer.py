# SPDX-License-Identifier: GPL-3.0-or-later
"""Modular Flight Engineer co-pilot assist and one-phrase power-mode executor."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_tools, sim_registry
from dcsctl.assists import auto_cms, combat_profiles
from dcsctl.core.aircraft_modules import capabilities_for_aircraft
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.flight_engineer import (
    EngineAssistDecision,
    EngineAssistProfile,
    PowerStep,
    decide_engine_assist,
    plan_power_mode,
)
from dcsctl.core.semantic_guard import is_destructive_request

_GENERIC_QUERY_TOKENS = frozenset({"control", "mode", "switch", "both", "auto"})
_toggled_autothrottle: set[tuple[str, str]] = set()


def _is_autothrottle_toggled(key: tuple[str, str]) -> bool:
    with combat_profiles._power_lock:
        return key in _toggled_autothrottle


def _mark_autothrottle_toggled(key: tuple[str, str]) -> None:
    with combat_profiles._power_lock:
        if len(_toggled_autothrottle) >= 64:
            _toggled_autothrottle.clear()
        _toggled_autothrottle.add(key)


def _clear_autothrottle_toggle(key: tuple[str, str]) -> None:
    with combat_profiles._power_lock:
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
    if isinstance(step.value, float) and "throttle" in q_low:
        for tool in tools:
            if tool.label.strip().lower() in ("thrust", "throttle", "throttle both"):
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
