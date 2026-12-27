# SPDX-License-Identifier: GPL-3.0-or-later
"""Modular Flight Engineer co-pilot assist and one-phrase power-mode executor."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from dcsctl.adapters import auto_cms, dcs_tools, sim_registry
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


def _execute_bms_power_mode(settings: ChatSettings, mode: str) -> str | None:
    if "bms" not in settings.enabled_sims:
        return None
    active = sim_registry.active_optional_sim(("bms",))
    if active is None:
        return None
    plugin, ctx, _ = active
    ac = ctx.aircraft or "F-16C_50"
    plan = plan_power_mode(ac, mode)
    if not plan.steps:
        return plan.summary
    bound_ids = {c.identifier.lower() for c in plugin.list_controls("", limit=2000) if c.bindings}
    if plan.mode == "approach":
        if "18" in ac and "simf18throttleatc" in bound_ids:
            cb, exact = "SimF18ThrottleATC", True
        else:
            return (
                f"Falcon BMS {ac} has no bound approach auto-throttle control; "
                "adjust throttle manually."
            )
    elif plan.mode == "combat" and "afabfull" in bound_ids:
        cb, exact = "AFABFull", True
    elif plan.mode == "idle" and "afidle" in bound_ids:
        cb, exact = "AFIdle", True
    elif plan.mode in ("combat", "takeoff", "climb", "max_continuous"):
        cb, exact = "AFCoarseThrottleUp", False
    else:
        cb, exact = "AFCoarseThrottleDown", False
    out = sim_registry.execute_sim_control(
        f"sim:bms:{cb}",
        settings.enabled_sims,
        aircraft=ctx.aircraft or plugin.display_name,
        session=ctx.session or "bms-live",
        user_text="",
    )
    if exact:
        return f"{plan.summary} Applied: {out}."
    direction = "up" if cb == "AFCoarseThrottleUp" else "down"
    return (
        f"Falcon BMS coarse throttle step {direction} (relative; adjust lever for exact "
        f"{plan.mode} setting). Applied: {out}."
    )


def execute_power_mode(  # noqa: PLR0912 - ordered multi-sim and warbird safety dispatch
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
    aircraft, session = state["aircraft"], state["session"]
    plan = plan_power_mode(aircraft, mode)
    if not plan.steps:
        return plan.summary
    ordered = len(plan.steps) > 1 and capabilities_for_aircraft(aircraft).is_warbird
    applied: list[str] = []
    aborted_at = ""
    for step in plan.steps:
        if stop.is_set():
            raise InterruptedError("Command cancelled.")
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
    return f"{plan.summary} Applied: {', '.join(applied)}."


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
