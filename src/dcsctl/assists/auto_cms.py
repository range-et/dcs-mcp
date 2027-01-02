# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic bounded Auto-CMS (Training Wheels) co-pilot controller across all enabled sims."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from dcsctl.adapters import dcs_runtime, dcs_tools, sim_registry, world_state
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.core.assists import (
    AssistDecision,
    CmsActionKind,
    CombatBrainProfile,
    FlightContext,
    ThreatState,
    decide_auto_cms,
    parse_dcs_flight_context,
    should_prompt_auto_cms,
)
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.semantic_guard import is_destructive_request
from dcsctl.sims import SimPlugin

_BINGO_REPEAT_S = 15.0
_CMS_PROMPT_COOLDOWN_S = 45.0
_DCS_FRESH_S = 3.0
_NON_DISPENSE_WORDS = (
    "power",
    "mode",
    "select",
    "jett",
    "continuously",
    "decrease",
    "increase",
    "interval",
    "program",
    "knob",
    "cover",
    "guard",
    "reset",
    "test",
    "lamp",
    "light",
    "display",
)
_CMS_QUERIES: dict[CmsActionKind, tuple[str, ...]] = {
    "flare": (
        "countermeasures flares dispense",
        "dispense switch - aft",
        "countermeasures management switch - fwd",
        "chaff/flare dispense button",
        "countermeasures release",
        "countermeasure dispense",
        "cm auto pushbutton",
        "chaff auto pushbutton",
        "cm bank",
    ),
    "chaff": (
        "countermeasures chaff dispense",
        "chaff dispense",
        "dispense switch - forward",
        "countermeasures management switch - fwd",
        "chaff/flare dispense button",
        "countermeasures release",
        "countermeasure dispense",
        "cm auto pushbutton",
        "chaff auto pushbutton",
        "cm bank",
    ),
    "both": (
        "chaff/flare dispense button",
        "countermeasures management switch - fwd",
        "countermeasures release",
        "cm auto pushbutton",
        "chaff auto pushbutton",
        "cm bank",
    ),
}


def _is_non_dispense_label(label: str) -> bool:
    low = label.lower()
    if any(bad in low for bad in _NON_DISPENSE_WORDS):
        return True
    if any(w in low for w in ("salvo", "burst")) and "ale-29a" not in low:
        return True
    cleaned = re.sub(r"center\s*\(\s*off\s*\)|/\s*\(\s*off\s*\)", "", low)
    return bool(re.search(r"\boff\b", cleaned))


def _eligible_cms_tools(profile: Path, aircraft: str) -> list[Tool]:
    return [
        t
        for t in dcs_tools.commands(profile, aircraft)
        if not t.unavailable
        and not t.value_schema
        and not is_destructive_request("", t.label)
        and not _is_non_dispense_label(t.label)
        and not (aircraft == "FA-18C_hornet" and "dispense button" in t.label.lower())
    ]


def _first_match(tools: list[Tool], queries: tuple[str, ...]) -> tuple[str, str] | None:
    for query in queries:
        for tool in tools:
            if dcs_tools.matches(tool.label, query):
                return dcs_tools.command_id(tool), tool.label
    return None


def pick_dcs_cms_command(
    profile: Path, aircraft: str, action: CmsActionKind
) -> tuple[str, str] | None:
    """Select the best available countermeasure command ID + label for the active DCS aircraft."""
    cmds = pick_dcs_cms_commands(profile, aircraft, action)
    return cmds[0] if cmds else None


def pick_dcs_cms_commands(
    profile: Path,
    aircraft: str,
    action: CmsActionKind,
    threat: ThreatState | None = None,
) -> tuple[tuple[str, str], ...]:
    """Select one or two CMS dispense commands (supports separate FC3 chaff + flare binds)."""
    if action == "none":
        return ()
    tools = _eligible_cms_tools(profile, aircraft)
    if not tools:
        return ()
    if action != "both":
        hit = _first_match(tools, _CMS_QUERIES[action])
        return (hit,) if hit is not None else ()
    combined = _first_match(tools, _CMS_QUERIES["both"])
    if combined is not None:
        return (combined,)
    picks: list[tuple[str, str]] = []
    if threat is None or threat.flare_count != 0:
        fl = _first_match(tools, _CMS_QUERIES["flare"])
        if fl is not None:
            picks.append(fl)
    if threat is None or threat.chaff_count != 0:
        ch = _first_match(tools, _CMS_QUERIES["chaff"])
        if ch is not None and ch not in picks:
            picks.append(ch)
    return tuple(picks)


def _detect_combat_mode(ctx: FlightContext, threat: ThreatState, alerts: tuple[str, ...]) -> bool:
    if threat.active_station.strip():
        return True
    if any(a in ("Master Arm ARM", "Mode A/A", "Mode A/G") for a in alerts):
        return True
    return any(n in ("Master Arm ARM", "Mode A/A", "Mode A/G") for n in ctx.cockpit_notes)


def read_dcs_state(
    dcs_dir: str, now: float | None = None
) -> tuple[FlightContext, ThreatState] | None:
    """Read fresh DCS bridge status.txt into (FlightContext, ThreatState) or None if offline."""
    if not dcs_dir.strip():
        return None
    profile = Path(dcs_dir)
    status = dcs_runtime.fresh_bridge_status(profile, _DCS_FRESH_S, now=now)
    if not status or not status.get("aircraft") or not status.get("session"):
        return None
    ctx, threat = parse_dcs_flight_context(status)
    alerts, enriched = world_state.get_world_engine().read_dcs_cockpit_state(
        profile, status, threat
    )
    enriched, _ = world_state.read_dcs_shot_threat(profile, status, enriched)
    if alerts:
        ctx = ctx.model_copy(update={"cockpit_notes": alerts})
    return ctx, enriched


class AutoCmsController:
    """Stateful cooldown-guarded Auto-CMS co-pilot loop for DCS, Falcon BMS, and Nuclear Option."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.last_dispense_at = float("-inf")
        self.last_launch_at = float("-inf")
        self.last_bingo_alert_at = float("-inf")
        self.last_cms_prompt_at = float("-inf")
        self._session = ""
        self._cms_cap_cache: dict[tuple[str, str], bool] = {}
        self._hornet_bypass_session = ""

    def _has_dcs_cms(self, dcs_dir: str, aircraft: str) -> bool:
        key = (dcs_dir, aircraft)
        with self._lock:
            cached = self._cms_cap_cache.get(key)
        if cached is not None:
            return cached
        try:
            capable = bool(pick_dcs_cms_commands(Path(dcs_dir), aircraft, "both"))
        except (DcsctlError, OSError, ValueError):
            return False
        with self._lock:
            self._cms_cap_cache[key] = capable
        return capable

    def _active_state(
        self, settings: ChatSettings, wall_now: float | None
    ) -> tuple[SimPlugin | None, FlightContext, ThreatState] | None:
        return sim_registry.resolve_active_flight_state(
            settings, lambda d, t: read_dcs_state(d, now=t), wall_now=wall_now
        )

    def step(
        self,
        settings: ChatSettings,
        stop: threading.Event,
        *,
        now: float | None = None,
        wall_now: float | None = None,
        profile: CombatBrainProfile | None = None,
    ) -> AssistDecision | None:
        """Evaluate live threat state, dispense CMS when equipped, and emit Virtual RIO callouts."""
        if stop.is_set() or not settings.commands_enabled:
            return None
        ts = time.monotonic() if now is None else now
        active = self._active_state(settings, wall_now)
        if active is None:
            return None
        plugin, ctx, threat = active
        with self._lock:
            if ctx.session != self._session:
                self._session = ctx.session
                self._cms_cap_cache.clear()
                self._hornet_bypass_session = ""
                self.last_dispense_at = float("-inf")
                self.last_launch_at = float("-inf")
                self.last_bingo_alert_at = float("-inf")
                self.last_cms_prompt_at = float("-inf")
        if not settings.auto_countermeasures:
            return self._step_cms_prompt(settings, plugin, ctx, threat, ts)
        eff_profile = profile if profile is not None else CombatBrainProfile()
        if (
            plugin is None
            and eff_profile.auto_dispense
            and not self._has_dcs_cms(settings.dcs_dir, ctx.aircraft)
        ):
            eff_profile = eff_profile.model_copy(update={"auto_dispense": False})
        with self._lock:
            decision = decide_auto_cms(
                ctx,
                threat,
                self.last_dispense_at,
                ts,
                enabled=True,
                profile=eff_profile,
                last_launch_at=self.last_launch_at,
            )
            is_launch = threat.missile_launch or threat.ir_threat
            if decision.action != "none":
                dispatched = self._dispatch(settings, plugin, ctx, threat, decision.action, stop)
                done_ts = time.monotonic() if now is None else ts
                self.last_dispense_at = done_ts
                if is_launch:
                    self.last_launch_at = done_ts
                if decision.bingo_alert:
                    self.last_bingo_alert_at = done_ts
                if dispatched:
                    return decision
                callout = re.sub(
                    r"\s*\b(?:Countermeasures|Flares|Chaff)\s+out!", "", decision.callout
                ).strip()
                return (
                    AssistDecision(
                        action="none",
                        callout=callout,
                        reason="advisory",
                        bingo_alert=decision.bingo_alert,
                    )
                    if callout
                    else None
                )
            return self._record_non_dispense(decision, ts, is_launch)

    def _step_cms_prompt(
        self,
        settings: ChatSettings,
        plugin: SimPlugin | None,
        ctx: FlightContext,
        threat: ThreatState,
        ts: float,
    ) -> AssistDecision | None:
        if plugin is None and not self._has_dcs_cms(settings.dcs_dir, ctx.aircraft):
            return None
        combat_mode = _detect_combat_mode(ctx, threat, ctx.cockpit_notes)
        with self._lock:
            prompt = should_prompt_auto_cms(
                ctx,
                threat,
                False,
                self.last_cms_prompt_at,
                ts,
                cooldown_s=_CMS_PROMPT_COOLDOWN_S,
                combat_mode_active=combat_mode,
            )
            if prompt:
                self.last_cms_prompt_at = ts
                return AssistDecision(action="none", callout=prompt, reason="cms_prompt")
        return None

    def _record_non_dispense(
        self, decision: AssistDecision, ts: float, is_launch: bool
    ) -> AssistDecision | None:
        if not decision.callout and not (
            decision.bingo_alert and ts - self.last_bingo_alert_at >= _BINGO_REPEAT_S
        ):
            return None
        if decision.callout:
            self.last_dispense_at = ts
            if is_launch:
                self.last_launch_at = ts
        if decision.bingo_alert:
            if ts - self.last_bingo_alert_at < _BINGO_REPEAT_S:
                decision = decision.model_copy(update={"bingo_alert": ""})
            else:
                self.last_bingo_alert_at = ts
        return decision

    def _ensure_hornet_bypass(
        self, settings: ChatSettings, ctx: FlightContext, stop: threading.Event
    ) -> None:
        if ctx.aircraft != "FA-18C_hornet" or self._hornet_bypass_session == ctx.session:
            return
        profile = Path(settings.dcs_dir)
        vals = world_state.get_world_engine().read_dcs_bios_values(
            profile, ctx.aircraft, ctx.session, ("CMSD_DISPENSE_SW",)
        )
        if vals.get("CMSD_DISPENSE_SW") == 2:
            self._hornet_bypass_session = ctx.session
            return
        for tool in dcs_tools.commands(profile, ctx.aircraft):
            if (
                not tool.unavailable
                and tool.identifier == "CMSD_DISPENSE_SW"
                and tool.interface == "set_state"
            ):
                dcs_tools.execute(
                    settings, dcs_tools.command_id(tool), 2, ctx.aircraft, ctx.session, stop
                )
                self._hornet_bypass_session = ctx.session
                return

    def _dispatch(  # noqa: PLR0913, PLR0917
        self,
        settings: ChatSettings,
        plugin: SimPlugin | None,
        ctx: FlightContext,
        threat: ThreatState,
        action: CmsActionKind,
        stop: threading.Event,
    ) -> bool:
        sent_any = False
        try:
            if plugin is not None:
                plugin.dispense_cms(action, threat)
                return True
            self._ensure_hornet_bypass(settings, ctx, stop)
            picks = pick_dcs_cms_commands(Path(settings.dcs_dir), ctx.aircraft, action, threat)
            if not picks:
                return False
            for cid, _label in picks:
                dcs_tools.execute(settings, cid, None, ctx.aircraft, ctx.session, stop)
                sent_any = True
            return sent_any
        except (DcsctlError, OSError, ValueError):
            return sent_any
