# SPDX-License-Identifier: GPL-3.0-or-later
"""Modular Flight Engineer co-pilot assist and one-phrase power-mode executor."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from dcsctl.adapters import auto_cms, dcs_tools, sim_registry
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
    for tool in tools:
        if dcs_tools.matches(tool.label, step.control_query):
            return dcs_tools.command_id(tool), tool.label
    key_tokens = [
        tok for tok in step.control_query.lower().split() if tok not in _GENERIC_QUERY_TOKENS
    ]
    ranked = dcs_tools.rank_commands(tools, step.control_query)
    if ranked and key_tokens and any(tok in ranked[0].label.lower() for tok in key_tokens):
        return dcs_tools.command_id(ranked[0]), ranked[0].label
    return None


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
    profile = Path(settings.dcs_dir) if settings.dcs_dir.strip() else Path(".")
    state = dcs_tools.identity(profile)
    aircraft, session = state["aircraft"], state["session"]
    plan = plan_power_mode(aircraft, mode)
    if not plan.steps:
        return plan.summary
    applied: list[str] = []
    for step in plan.steps:
        if stop.is_set():
            raise InterruptedError("Command cancelled.")
        matched = _match_step_tool(profile, aircraft, step)
        if matched is None:
            continue
        cid, label = matched
        try:
            dcs_tools.execute(settings, cid, step.value, aircraft, session, stop, user_text="")
            applied.append(label)
        except (DcsctlError, OSError, ValueError):
            continue
    if not applied:
        return f"{plan.summary} (No matching writable controls in live catalogue.)"
    return f"{plan.summary} Applied: {', '.join(applied)}."


class FlightEngineerController:
    """Modular background Flight Engineer loop (active for DCS/BMS; skipped for Nuclear Option)."""

    def __init__(self, profile: EngineAssistProfile | None = None) -> None:
        self._profile = profile or EngineAssistProfile()
        self._last_alert_at: dict[str, float] = {}

    def reset(self) -> None:
        self._last_alert_at.clear()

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
        dcs_state = (
            auto_cms.read_dcs_state(settings.dcs_dir, now=wall_now)
            if "dcs" in settings.enabled_sims
            else None
        )
        if dcs_state is not None:
            ctx = dcs_state[0]
        else:
            opt = sim_registry.active_optional_sim(settings.enabled_sims)
            if opt is None:
                return None
            ctx = opt[1]
        key = f"{ctx.sim}:{ctx.session}"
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
                execute_power_mode(settings, "radiators_open", stop)
            except (DcsctlError, OSError, ValueError, InterruptedError):
                return None
        self._last_alert_at[key] = ts
        return decision
