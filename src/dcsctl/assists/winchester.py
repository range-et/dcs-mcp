# SPDX-License-Identifier: GPL-3.0-or-later
"""Winchester auto-weapon-switch assist: selects next onboard A/A weapon when a type runs dry."""

from __future__ import annotations

import threading
from pathlib import Path

from dcsctl.adapters import dcs_runtime
from dcsctl.assists import combat_profiles
from dcsctl.assists.combat_profiles import AircraftCombatProfile, reset_winchester_state
from dcsctl.core.chat import ChatSettings

__all__ = ["check_winchester_weapon_switch", "reset_winchester_state"]


def _live_combat_stores(
    settings: ChatSettings,
) -> tuple[Path, str, str, str, AircraftCombatProfile] | None:
    dcs_dir = settings.dcs_dir.strip()
    if not settings.commands_enabled or "dcs" not in settings.enabled_sims or not dcs_dir:
        return None
    profile = Path(dcs_dir)
    st = dcs_runtime.fresh_bridge_status(profile, 3.0)
    if (
        not st
        or st.get("paused") == "true"
        or st.get("multiplayer") == "true"
        or "flight.payload.stores" not in st
    ):
        return None
    aircraft = st.get("aircraft", "").strip()
    session = st.get("session", "").strip()
    stores = st.get("flight.payload.stores", "").strip().lower()
    cprof = combat_profiles.combat_profile_for(aircraft)
    if cprof is None or not cprof.weapons or not session or not stores:
        return None
    return profile, aircraft, session, stores, cprof


def check_winchester_weapon_switch(settings: ChatSettings, stop: threading.Event) -> str | None:
    """Auto-select the next onboard A/A weapon on ANY supported aircraft when a type hits 0."""
    live = None if stop.is_set() else _live_combat_stores(settings)
    if live is None:
        return None
    profile, aircraft, session, stores, cprof = live
    cur = combat_profiles._slot_presence(cprof, stores)
    key = (aircraft, session)
    with combat_profiles._power_lock:
        prev = combat_profiles._winchester_state.get(key)
        if prev is None:
            combat_profiles._winchester_state.clear()
            combat_profiles._winchester_state[key] = cur
            return None
        combat_profiles._winchester_state[key] = cur
    dropped = [
        slot.name
        for slot, had, has in zip(cprof.weapons, prev, cur, strict=True)
        if had and not has
    ]
    if not dropped:
        return None
    plan = combat_profiles._read_dcs_radar_plan(profile, 0)
    active = plan.get("active") if plan else None
    rng = float(str(active.get("range_nm", 99.0))) if isinstance(active, dict) else 99.0
    next_name, wpn_query = combat_profiles.select_best_weapon(cprof, stores, rng)
    if not wpn_query or not combat_profiles._execute_profile_query(
        settings, aircraft, session, wpn_query, stop
    ):
        return None
    if next_name == "Guns" or wpn_query == cprof.gun_query:
        return "Winchester missiles — Guns selected."
    return f"Winchester {'/'.join(dropped)} — switched to {next_name}."
