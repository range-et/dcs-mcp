# SPDX-License-Identifier: GPL-3.0-or-later
"""Lazy modular simulator plugin registry (DCS core + optional Falcon BMS & Nuclear Option)."""

from __future__ import annotations

import importlib
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dcsctl.adapters import world_state
from dcsctl.core.aircraft_modules import split_aircraft_query
from dcsctl.core.assists import (
    SUPPORTED_SIMS,
    FlightContext,
    SimId,
    ThreatState,
)
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.semantic_guard import check_command_semantics, evaluate_repeat_guard
from dcsctl.sims import (
    SIM_INSTALL_SPECS,
    SimPlugin,
    discover_sim_install,
    guard_singleplayer_unpaused,
)

_PLUGIN_MODULES: dict[str, tuple[str, str]] = {
    "bms": ("dcsctl.sims.bms", "BmsSimPlugin"),
    "nuclear_option": ("dcsctl.sims.nuclear_option", "NuclearOptionPlugin"),
}

_CACHE_LOCK = threading.Lock()
_PLUGIN_CACHE: dict[str, SimPlugin] = {}


def available_sim_ids() -> tuple[SimId, ...]:
    return SUPPORTED_SIMS


def clear_plugin_cache() -> None:
    """Clear cached optional simulator plugin instances."""
    with _CACHE_LOCK:
        _PLUGIN_CACHE.clear()


def load_plugin(sim_id: SimId) -> SimPlugin | None:
    """Lazily import, instantiate, and cache one optional simulator plugin, or None."""
    target = _PLUGIN_MODULES.get(sim_id)
    if target is None:
        return None
    with _CACHE_LOCK:
        cached = _PLUGIN_CACHE.get(sim_id)
        if cached is not None:
            return cached
        module_name, class_name = target
        try:
            mod = importlib.import_module(module_name)
            cls = getattr(mod, class_name)
            plugin: SimPlugin = cls()
        except (ImportError, AttributeError, OSError):
            return None
        _PLUGIN_CACHE[sim_id] = plugin
        return plugin


def detect_installed_sims(dcs_dir: Path | None = None) -> dict[SimId, Path | None]:
    """Discover installed simulator roots on disk without importing disabled optional plugins."""
    return {
        "dcs": dcs_dir if dcs_dir is not None and dcs_dir.is_dir() else None,
        "bms": discover_sim_install("bms", specs=SIM_INSTALL_SPECS),
        "nuclear_option": discover_sim_install("nuclear_option", specs=SIM_INSTALL_SPECS),
    }


def active_optional_sim(
    enabled_sims: tuple[SimId, ...],
) -> tuple[SimPlugin, FlightContext, ThreatState] | None:
    """Return the first enabled optional simulator currently reporting live state."""
    for sim_id in enabled_sims:
        if sim_id == "dcs":
            continue
        plugin = load_plugin(sim_id)
        if plugin is None:
            continue
        state = plugin.read_state()
        if state is not None:
            return plugin, state[0], state[1]
    return None


def detected_optional_sim_label(enabled_sims: tuple[SimId, ...]) -> str:
    """Return a concise status-bar label for any live optional sim, or empty string."""
    live = active_optional_sim(enabled_sims)
    if live is not None:
        plugin, ctx, _ = live
        ac = ctx.aircraft or plugin.display_name
        return f"Sim: {plugin.display_name} | Aircraft: {ac}"
    return ""


def resolve_active_flight_state(
    settings: ChatSettings,
    read_dcs: Callable[[str, float | None], tuple[FlightContext, ThreatState] | None],
    *,
    wall_now: float | None = None,
) -> tuple[SimPlugin | None, FlightContext, ThreatState] | None:
    """Resolve active flight/threat state across DCS (if enabled) or optional simulator plugins."""
    if "dcs" in settings.enabled_sims:
        dcs_state = read_dcs(settings.dcs_dir, wall_now)
        if dcs_state is not None:
            return None, dcs_state[0], dcs_state[1]
    return active_optional_sim(settings.enabled_sims)


def _norm_ac_token(value: str) -> str:
    ac_hint, _ = split_aircraft_query(value)
    return re.sub(r"[^a-z0-9]+", "", (ac_hint or value).strip().lower())


def _matches_requested_aircraft(req: str, ac: str, display_name: str) -> bool:
    if not req:
        return True
    rl = req.strip().lower()
    rn = _norm_ac_token(req)
    return (
        ac.strip().lower() == rl
        or (bool(rn) and _norm_ac_token(ac) == rn)
        or display_name.strip().lower() == rl
    )


def _select_optional_sim(
    enabled_sims: tuple[SimId, ...], req: str
) -> tuple[SimPlugin, FlightContext | None, ThreatState | None] | None:
    running: SimPlugin | None = None
    for sim_id in enabled_sims:
        if sim_id == "dcs":
            continue
        cand = load_plugin(sim_id)
        if cand is None:
            continue
        state = cand.read_state()
        if state is not None:
            cand_ac = state[0].aircraft or cand.display_name
            if _matches_requested_aircraft(req, cand_ac, cand.display_name):
                return cand, state[0], state[1]
        elif (
            running is None
            and cand.is_running()
            and _matches_requested_aircraft(req, cand.display_name, cand.display_name)
        ):
            running = cand
    return (running, None, None) if running is not None else None


def list_active_sim_controls(
    enabled_sims: tuple[SimId, ...],
    query: str,
    limit: int = 12,
    *,
    allow_destructive: bool = False,
    aircraft: str = "",
) -> dict[str, Any] | None:
    """List ranked controls and live context for the active optional sim (BMS / Nuclear Option)."""
    picked = _select_optional_sim(enabled_sims, aircraft.strip())
    if picked is None:
        return None
    plugin, ctx, threat = picked
    controls = plugin.list_controls(query, limit=limit, allow_destructive=allow_destructive)
    ac = ctx.aircraft if ctx and ctx.aircraft else plugin.display_name
    if ctx is None:
        sess = "offline"
        live_ctx = f"Flight state: MENU/2D ({plugin.display_name} — enter cockpit for commands)."
    elif ctx.multiplayer:
        sess = "offline"
        live_ctx = f"Flight state: MULTIPLAYER ({plugin.display_name} — commands blocked)."
    else:
        sess = ctx.session or f"{plugin.sim_id}-live"
        snap = world_state.get_world_engine().record_optional_sim(
            plugin, ctx, threat or ThreatState()
        )
        live_ctx = "\n".join(part for part in (snap.flight_text, snap.world_text) if part)
    prefix = f"{plugin.sim_id}:"
    return {
        "sim": plugin.sim_id,
        "aircraft": ac,
        "session": sess,
        "live_ctx": live_ctx,
        "commands": [
            {
                "id": f"sim:{c.control_id}"
                if c.control_id.startswith(prefix)
                else f"sim:{plugin.sim_id}:{c.control_id}",
                "label": c.label,
                "category": c.category,
                "interface": c.interface,
                "bindings": list(c.bindings),
                "unavailable": c.unavailable,
            }
            for c in controls
        ],
    }


def _resolve_control_info(plugin: SimPlugin, ctrl_id: str) -> tuple[str, str]:
    needle = ctrl_id.lower()
    for entry in plugin.list_controls("", limit=10000, allow_destructive=True):
        cid = entry.control_id.lower()
        ident_l = entry.identifier.lower()
        if (
            cid == needle
            or cid.endswith(f":{needle}")
            or ident_l in (needle, f"action_{needle}")
            or entry.label.lower() == needle
        ):
            return entry.label, entry.identifier
    return ctrl_id, ""


def _resolve_control_label(plugin: SimPlugin, ctrl_id: str) -> str:
    return _resolve_control_info(plugin, ctrl_id)[0]


def _guard_label(label: str, ident: str) -> str:
    if ident and not ident.lower().startswith("action_") and ident.lower() not in label.lower():
        return f"{label} ({ident})"
    return label


def _enforce_sim_guard(user_text: str, g_label: str, allow_destructive: bool) -> bool:
    g_status, g_detail = evaluate_repeat_guard(user_text, g_label)
    if user_text.strip():
        err = check_command_semantics(user_text, g_label, "keybind", None)
        if err == "repeat_call_required":
            if not allow_destructive:
                raise InvalidInputError(g_detail)
        elif err:
            raise InvalidInputError(err)
        return allow_destructive or g_status == "satisfied"
    if g_status == "repeat_required" and not allow_destructive:
        raise InvalidInputError(g_detail)
    return allow_destructive


def execute_sim_control(  # noqa: PLR0913 - explicit multi-sim session and safety boundary
    command_id: str,
    enabled_sims: tuple[SimId, ...],
    *,
    aircraft: str = "",
    session: str = "",
    user_text: str = "",
    allow_destructive: bool = False,
) -> str:
    """Dispatch a discovered ``sim:<sim_id>:<control_id>`` command via its optional SimPlugin."""
    parts = command_id.split(":", 2)
    if len(parts) != 3 or parts[0] != "sim" or not parts[2].strip():
        raise InvalidInputError(f"Malformed multi-sim command ID: {command_id!r}.")
    raw_sim, ctrl_id = parts[1], parts[2]
    if raw_sim not in enabled_sims or raw_sim == "dcs":
        raise InvalidInputError(f"Simulator {raw_sim!r} is not enabled.")
    plugin = load_plugin(raw_sim)
    if plugin is None:
        raise InvalidInputError(f"Simulator plugin {raw_sim!r} is unavailable.")
    state = plugin.read_state()
    if state is None:
        raise InvalidInputError(f"{plugin.display_name} is not in an active flight session.")
    guard_singleplayer_unpaused(state, plugin.display_name)
    ctx = state[0]
    live_ac = ctx.aircraft or plugin.display_name
    live_sess = ctx.session or f"{plugin.sim_id}-live"
    if (aircraft and live_ac != aircraft) or (session and live_sess != session):
        raise InvalidInputError("Aircraft/session changed. Start the command again.")
    label, ident = _resolve_control_info(plugin, ctrl_id)
    effective_allow = _enforce_sim_guard(user_text, _guard_label(label, ident), allow_destructive)
    try:
        out = plugin.execute_control(ctrl_id, allow_destructive=effective_allow)
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    if out.startswith(("Refused destructive", "Unknown ")):
        raise InvalidInputError(out)
    return out
