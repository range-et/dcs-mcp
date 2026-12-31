# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared aircraft combat profiles, stores helpers, and step-tool dispatch for Joker assists."""

from __future__ import annotations

import math
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dcsctl.adapters import (
    catalog_actions,
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    sim_registry,
    world_state,
)
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.guided_coach import CoachSession
from dcsctl.core.semantic_guard import is_destructive_request
from dcsctl.core.tactical import compute_aspect, compute_radar_plan

_power_lock = threading.Lock()
_bvr_scope_ready: set[tuple[str, str]] = set()
_winchester_state: dict[tuple[str, str], tuple[bool, ...]] = {}
_last_radar_target: dict[tuple[str, str], str] = {}
_radar_est_elev_deg: dict[tuple[str, str], float] = {}
_radar_in_acm: set[tuple[str, str]] = set()


@dataclass(frozen=True)
class WeaponSlot:
    """Declarative air-to-air weapon slot for multi-aircraft stores & Winchester resolution."""

    name: str
    store_tokens: tuple[str, ...]
    select_query: str
    max_range_nm: float
    is_ir: bool = False
    needs_stt: bool = False


@dataclass(frozen=True)
class AircraftCombatProfile:
    """Declarative radar & weapon orchestration profile shared across all supported aircraft."""

    aircraft_family: str
    lock_bios_fields: tuple[str, ...] = ()
    bvr_setup_queries: tuple[str, ...] = ()
    tws_lock_seq: tuple[str, ...] = ()
    stt_lock_seq: tuple[str, ...] = ()
    acm_vert_seq: tuple[str, ...] = ()
    acm_wide_seq: tuple[str, ...] = ()
    acm_helmet_seq: tuple[str, ...] = ()
    lock_trigger_queries: tuple[str, ...] = ()
    unlock_query: str = ""
    elev_query: str = ""
    elev_axis_bios: str = ""
    weapons: tuple[WeaponSlot, ...] = ()
    gun_query: str = ""
    supports_tws_multitrack: bool = False
    power_opr_query: str = ""
    power_opr_bios: tuple[str, int] = ("", 0)
    aa_mode_query: str = ""
    hmd_bios_field: str = ""
    tws_mode_query: str = ""
    tws_requires_radar_page: bool = False
    range_inc_query: str = ""
    range_dec_query: str = ""
    range_presets: tuple[tuple[int, str], ...] = ()
    cycle_ls_query: str = ""
    max_radar_range_nm: float = 80.0
    gimbal_deg: float = 60.0
    has_hmd: bool = False


_COMBAT_PROFILES: dict[str, AircraftCombatProfile] = {
    "FA-18C_hornet": AircraftCombatProfile(
        aircraft_family="FA-18C_hornet",
        lock_bios_fields=("LS_LOCK", "LS_SHOOT"),
        bvr_setup_queries=("Right MDI PB 5", "Right MDI PB 13", "Right MDI PB 6"),
        tws_lock_seq=("Sensor Control Switch - Right",),
        stt_lock_seq=("Sensor Control Switch - Right",),
        acm_vert_seq=("Sensor Control Switch - Fwd", "Sensor Control Switch - Aft"),
        acm_wide_seq=("Sensor Control Switch - Fwd", "Sensor Control Switch - Left"),
        acm_helmet_seq=("Sensor Control Switch - Fwd",),
        lock_trigger_queries=("Sensor Control Switch - Right", "Sensor Control Switch - Fwd"),
        unlock_query="Undesignate/Nose Wheel Steer Switch",
        elev_query="Radar Elevation Control",
        elev_axis_bios="THROTTLE_RADAR_ELEV",
        weapons=(
            WeaponSlot("AMRAAM", ("120", "amraam"), "Select AMRAAM", 40.0),
            WeaponSlot(
                "Sparrow",
                ("sparrow", "aim-7", "aim_7", "7m", "7f", "7p"),
                "Select Sparrow",
                20.0,
                needs_stt=True,
            ),
            WeaponSlot(
                "Sidewinder",
                ("sidewinder", "aim-9", "aim_9", "9m", "9x", "9l"),
                "Select Sidewinder",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="Select Gun",
        supports_tws_multitrack=True,
        power_opr_query="Radar Switch - OPR",
        power_opr_bios=("RADAR_SW", 2),
        aa_mode_query="A/A Master Mode Button",
        hmd_bios_field="HMD_OFF_BRT",
        tws_mode_query="Right MDI PB 5",
        tws_requires_radar_page=True,
        range_inc_query="Right MDI PB 11",
        range_dec_query="Right MDI PB 12",
        cycle_ls_query="Undesignate/Nose Wheel Steer Switch",
        max_radar_range_nm=80.0,
        gimbal_deg=65.0,
        has_hmd=True,
    ),
    "F-16C_50": AircraftCombatProfile(
        aircraft_family="F-16C_50",
        tws_lock_seq=("Target Management Switch - Right",),
        stt_lock_seq=("Target Management Switch - Right", "Target Management Switch - Up"),
        acm_vert_seq=(
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
            "Target Management Switch - Up",
        ),
        acm_wide_seq=(
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
            "Target Management Switch - Up",
        ),
        acm_helmet_seq=(
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
            "Target Management Switch - Right",
        ),
        lock_trigger_queries=("Target Management Switch - Right", "Target Management Switch - Up"),
        unlock_query="Target Management Switch - Down",
        elev_query="ANT ELEV Knob",
        weapons=(
            WeaponSlot("AMRAAM", ("120", "amraam"), "NWS A/R DISC MSL STEP Button", 40.0),
            WeaponSlot(
                "Sidewinder",
                ("sidewinder", "aim-9", "aim_9", "9m", "9x", "9l"),
                "NWS A/R DISC MSL STEP Button",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="DOGFIGHT/Missile Override Switch - DOGFIGHT",
        supports_tws_multitrack=True,
        power_opr_query="FCR Switch - FCR",
        power_opr_bios=("FCR_PWR_SW", 1),
        aa_mode_query="DOGFIGHT/Missile Override Switch - MISSILE OVERRIDE",
        tws_mode_query="Left MFD OSB 2",
        tws_requires_radar_page=True,
        range_inc_query="Left MFD OSB 20",
        range_dec_query="Left MFD OSB 19",
        cycle_ls_query="Target Management Switch - Right",
        max_radar_range_nm=80.0,
        gimbal_deg=60.0,
        has_hmd=True,
    ),
    "F-14B": AircraftCombatProfile(
        aircraft_family="F-14B",
        lock_bios_fields=(
            "PLT_SEAM_LOCK",
            "RIO_DDD_LIGHT_PDSTT_1",
            "RIO_DDD_LIGHT_PDSTT_2",
            "RIO_DDD_LIGHT_PSTT_1",
            "RIO_DDD_LIGHT_PSTT_2",
            "RIO_RADAR_PDSTT",
            "RIO_RADAR_PSTT",
            "RIO_TID_TRACKHOLD_LIGHT",
        ),
        bvr_setup_queries=("jester:wcs_on",),
        tws_lock_seq=("jester:tws",),
        stt_lock_seq=("jester:stt_enemy_ahead",),
        acm_vert_seq=("Target designate up / VSL HI",),
        acm_wide_seq=("Target designate fwd / PAL",),
        acm_helmet_seq=("Target designate fwd / PAL",),
        lock_trigger_queries=("Target designate fwd / PAL", "jester:stt_enemy_ahead"),
        unlock_query="jester:break_lock",
        weapons=(
            WeaponSlot(
                "Phoenix", ("54", "phoenix"), "Weapon Selector Sparrow or Phoenix Missiles", 60.0
            ),
            WeaponSlot(
                "Sparrow",
                ("sparrow", "aim-7", "aim_7", "7m", "7f"),
                "Weapon Selector Sparrow or Phoenix Missiles",
                20.0,
                needs_stt=True,
            ),
            WeaponSlot(
                "Sidewinder",
                ("sidewinder", "aim-9", "aim_9", "9m", "9l"),
                "Weapon Selector Sidewinder Missiles",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="Weapon Selector Gun",
        supports_tws_multitrack=True,
        power_opr_query="jester:wcs_on",
        aa_mode_query="Air-to-Air Mode",
        tws_mode_query="jester:tws",
        tws_requires_radar_page=False,
        range_presets=(
            (25, "jester:range_25"),
            (50, "jester:range_50"),
            (100, "jester:range_100"),
            (200, "jester:range_200"),
            (400, "jester:range_400"),
        ),
        cycle_ls_query="jester:stt_enemy_ahead",
        max_radar_range_nm=100.0,
        gimbal_deg=65.0,
        has_hmd=False,
    ),
    "F-15C": AircraftCombatProfile(
        aircraft_family="F-15C",
        tws_lock_seq=("Target Lock",),
        stt_lock_seq=("Target Lock",),
        acm_vert_seq=("(3) Close Air Combat Vertical Scan Mode",),
        acm_wide_seq=("(4) Close Air Combat Bore Mode",),
        acm_helmet_seq=("(4) Close Air Combat Bore Mode",),
        lock_trigger_queries=("Target Lock",),
        unlock_query="Radar - Return To Search/NDTWS",
        elev_query="Scan Zone",
        weapons=(
            WeaponSlot(
                "BVR Missile",
                ("120", "amraam", "sparrow", "aim-7"),
                "Weapon Change",
                40.0,
            ),
            WeaponSlot(
                "IR Missile",
                ("sidewinder", "aim-9"),
                "Weapon Change",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="Cannon",
        supports_tws_multitrack=True,
        power_opr_query="Radar On/Off",
        aa_mode_query="(2) Air-to-Air Beyond Visual Range Modes",
        tws_mode_query="Radar RWS/TWS Mode Select",
        tws_requires_radar_page=False,
        range_inc_query="Radar | Display Zoom Out",
        range_dec_query="Radar | Display Zoom In",
        cycle_ls_query="Target Lock",
        max_radar_range_nm=80.0,
        gimbal_deg=60.0,
        has_hmd=False,
    ),
    "Su-27": AircraftCombatProfile(
        aircraft_family="Su-27",
        tws_lock_seq=("Target Lock",),
        stt_lock_seq=("Target Lock",),
        acm_vert_seq=("(3) Close Air Combat Vertical Scan Mode", "Target Lock"),
        acm_wide_seq=("(4) Close Air Combat Bore Mode", "Target Lock"),
        acm_helmet_seq=("(5) Close Air Combat HMD Helmet Mode", "Target Lock"),
        lock_trigger_queries=("Target Lock",),
        unlock_query="Return To Search",
        elev_query="Scan Zone",
        weapons=(
            WeaponSlot(
                "BVR Missile",
                ("r-77", "r-27", "77", "27"),
                "Weapon Change",
                35.0,
            ),
            WeaponSlot(
                "IR Missile",
                ("r-73", "r-60", "73", "60"),
                "Weapon Change",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="Cannon",
        supports_tws_multitrack=True,
        power_opr_query="Radar On/Off",
        aa_mode_query="(2) Air-to-Air Beyond Visual Range Modes",
        tws_mode_query="Radar RWS/TWS Mode Select",
        tws_requires_radar_page=False,
        range_inc_query="Radar | Display Zoom Out",
        range_dec_query="Radar | Display Zoom In",
        cycle_ls_query="Target Lock",
        max_radar_range_nm=54.0,
        gimbal_deg=60.0,
        has_hmd=True,
    ),
    "F-5E-3_FC": AircraftCombatProfile(
        aircraft_family="F-5E-3_FC",
        tws_lock_seq=("Target Lock",),
        stt_lock_seq=("Target Lock",),
        acm_vert_seq=("(4) Close Air Combat Bore Mode",),
        acm_wide_seq=("(4) Close Air Combat Bore Mode",),
        acm_helmet_seq=("(4) Close Air Combat Bore Mode",),
        lock_trigger_queries=("Target Lock",),
        unlock_query="Radar - Return To Search",
        weapons=(
            WeaponSlot(
                "Sidewinder",
                ("sidewinder", "aim-9", "aim_9", "9p", "9b", "9m"),
                "Weapon Change",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="Cannon",
        supports_tws_multitrack=False,
        power_opr_query="Radar On/Off",
        aa_mode_query="(2) Air-to-Air Beyond Visual Range Modes",
        range_inc_query="Radar | Display Zoom Out",
        range_dec_query="Radar | Display Zoom In",
        max_radar_range_nm=20.0,
        gimbal_deg=45.0,
        has_hmd=False,
    ),
    "F-5E-3": AircraftCombatProfile(
        aircraft_family="F-5E-3",
        tws_lock_seq=("Radar ACQ Button",),
        stt_lock_seq=("Radar ACQ Button",),
        acm_vert_seq=("Dogfight/Resume Search Switch - FWD",),
        acm_wide_seq=("Dogfight/Resume Search Switch - FWD",),
        acm_helmet_seq=("Dogfight/Resume Search Switch - AFT",),
        lock_trigger_queries=("Radar ACQ Button", "Dogfight/Resume Search Switch - FWD"),
        unlock_query="Dogfight/Resume Search Switch - CENTER-PRESS",
        elev_query="Radar Elevation",
        weapons=(
            WeaponSlot(
                "Sidewinder",
                ("sidewinder", "aim-9", "aim_9", "9p", "9b"),
                "Dogfight/Resume Search Switch - FWD",
                5.0,
                is_ir=True,
            ),
        ),
        gun_query="Dogfight/Resume Search Switch - AFT",
        supports_tws_multitrack=False,
        power_opr_query="Radar Mode Selector - OPER",
        range_inc_query="Radar Range Selector - Increase",
        range_dec_query="Radar Range Selector - Decrease",
        max_radar_range_nm=20.0,
        gimbal_deg=45.0,
        has_hmd=False,
    ),
}

_COMBAT_PROFILE_ALIASES: dict[str, str] = {
    "F-14A-135-GR": "F-14B",
    "F-14A-135-GR-Early": "F-14B",
    "F-14BU": "F-14B",
    "Su-33": "Su-27",
    "J-11A": "Su-27",
    "MiG-29A": "Su-27",
    "MiG-29S": "Su-27",
    "MiG-29G": "Su-27",
    "F-22A": "F-15C",
}


def combat_profile_for(aircraft: str) -> AircraftCombatProfile | None:
    """Resolve the declarative radar/weapon combat profile for any supported aircraft."""
    key = _COMBAT_PROFILE_ALIASES.get(aircraft, aircraft)
    return _COMBAT_PROFILES.get(key)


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
    plan = compute_radar_plan(snap, ox, oz, oh, alt_ft, target_index)
    active = plan.get("active")
    if isinstance(active, dict):
        aname = str(active.get("name", ""))
        hit = next((c for c in snap.contacts if c.name == aname), None)
        if hit is not None:
            asp = compute_aspect(ox, oz, hit.x, hit.z, hit.vx, hit.vz)
            asp_s = str(asp["aspect"])
            spd_kt = int(str(asp["speed_kt"]))
            plan = {
                **plan,
                "active": {**active, "aspect": asp_s, "speed_kt": spd_kt},
                "aspect": asp_s,
                "speed_kt": spd_kt,
            }
    return plan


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
        if is_destructive_request("", cand.label):
            continue
        ctoks = set(_norm_label(cand.label).split())
        if req_dirs and not all(_dir_matches(d, ctoks) for d in req_dirs):
            continue
        if sum(1 for tok in q_toks if tok in ctoks) >= need_hits:
            return cand, False
    return None, False


def read_aircraft_lock_state(profile: Path, aircraft: str, session: str) -> bool:
    """Read live DCS-BIOS lock lamp state declaratively via the aircraft's combat profile."""
    cprof = combat_profile_for(aircraft)
    if not session or cprof is None or not cprof.lock_bios_fields:
        return False
    vals = world_state.get_world_engine().read_dcs_bios_values(
        profile, aircraft, session, cprof.lock_bios_fields
    )
    return any(vals.get(field) == 1 for field in cprof.lock_bios_fields)


def _read_live_stores(profile: Path) -> str:
    st = dcs_runtime.fresh_bridge_status(profile, 3.0) or dcs_runtime.fresh_bridge_status(
        profile, 15.0
    )
    if st and "flight.payload.stores" in st:
        return st.get("flight.payload.stores", "").lower()
    latest = world_state.get_world_engine().latest()
    if latest is not None and latest.sim == "dcs":
        return latest.context.stores.lower()
    return ""


def _slot_presence(cprof: AircraftCombatProfile, stores: str) -> tuple[bool, ...]:
    low = stores.lower()
    return tuple(any(tok in low for tok in slot.store_tokens) for slot in cprof.weapons)


def select_best_weapon(
    cprof: AircraftCombatProfile,
    stores: str,
    range_nm: float,
    fallback_query: str = "",
) -> tuple[str, str]:
    """Choose (weapon_name, select_query) declaratively from live stores and target range."""
    if not stores:
        return "", fallback_query
    present = [
        slot for slot, has in zip(cprof.weapons, _slot_presence(cprof, stores), strict=True) if has
    ]
    if range_nm <= 6.0:
        ir = next((s for s in present if s.is_ir), None)
        if ir is not None:
            return ir.name, ir.select_query
    bvr_ff = next((s for s in present if not s.is_ir and not s.needs_stt), None)
    if bvr_ff is not None:
        return bvr_ff.name, bvr_ff.select_query
    bvr_sarh = next((s for s in present if not s.is_ir), None)
    if bvr_sarh is not None:
        return bvr_sarh.name, bvr_sarh.select_query
    if present:
        return present[0].name, present[0].select_query
    return "Guns", cprof.gun_query or fallback_query


def select_best_weapon_query(
    cprof: AircraftCombatProfile,
    stores: str,
    range_nm: float,
    fallback_query: str = "",
) -> str:
    """Choose the best onboard air-to-air weapon select query declaratively."""
    return select_best_weapon(cprof, stores, range_nm, fallback_query=fallback_query)[1]


def _profile_has_tws_fire_and_forget(cprof: AircraftCombatProfile, stores: str) -> bool:
    if not cprof.supports_tws_multitrack:
        return False
    if not stores:
        return True
    return any(
        (not slot.is_ir and not slot.needs_stt) and has
        for slot, has in zip(cprof.weapons, _slot_presence(cprof, stores), strict=True)
    )


def reset_winchester_state() -> None:
    """Clear tracked per-session missile & radar baselines for clean tests/restarts."""
    with _power_lock:
        _winchester_state.clear()
        _bvr_scope_ready.clear()
        _last_radar_target.clear()
        _radar_est_elev_deg.clear()
        _radar_in_acm.clear()


def _execute_profile_query(
    settings: ChatSettings,
    aircraft: str,
    session: str,
    query: str,
    stop: threading.Event,
) -> bool:
    if query.startswith("jester:"):
        try:
            cockpit_ops.send_jester(settings, query[7:], stop)
        except (DcsctlError, OSError, ValueError):
            return False
        return True
    tool, _ = _pick_dcs_step_tool(Path(settings.dcs_dir), aircraft, query)
    if tool is None:
        return False
    try:
        dcs_tools.execute(settings, dcs_tools.command_id(tool), None, aircraft, session, stop)
    except (DcsctlError, OSError, ValueError):
        return False
    return True


def _execute_bios_or_query(  # noqa: PLR0913 - explicit control execution options
    settings: ChatSettings,
    aircraft: str,
    session: str,
    query: str,
    stop: threading.Event,
    *,
    bios_field: str = "",
    bios_value: int | None = None,
) -> bool:
    if bios_field and bios_value is not None:
        tool, matched = _pick_dcs_step_tool(
            Path(settings.dcs_dir),
            aircraft,
            query or bios_field,
            want_value=True,
            bios_field=bios_field,
        )
        if tool is not None and matched:
            try:
                dcs_tools.execute(
                    settings, dcs_tools.command_id(tool), bios_value, aircraft, session, stop
                )
            except (DcsctlError, OSError, ValueError):
                pass
            else:
                return True
    return bool(query) and _execute_profile_query(settings, aircraft, session, query, stop)


def _ensure_bvr_scope(
    settings: ChatSettings,
    coach: CoachSession,
    cprof: AircraftCombatProfile,
    stop: threading.Event,
) -> None:
    if not coach.session or not cprof.bvr_setup_queries:
        return
    key = (coach.aircraft, coach.session)
    with _power_lock:
        if key in _bvr_scope_ready:
            return
        _bvr_scope_ready.add(key)
    for q in cprof.bvr_setup_queries:
        _execute_profile_query(settings, coach.aircraft, coach.session, q, stop)


def _run_profile_seq(  # noqa: PLR0913 - explicit control sequence runner params
    settings: ChatSettings,
    coach: CoachSession,
    seq: tuple[str, ...],
    stop: threading.Event,
    *,
    is_live: bool,
    final_wait: float = 0.45,
) -> bool:
    if not seq:
        return False
    for idx, q in enumerate(seq):
        if not _execute_profile_query(settings, coach.aircraft, coach.session, q, stop):
            return False
        if is_live and idx + 1 < len(seq):
            stop.wait(0.25)
    if is_live and final_wait > 0:
        stop.wait(final_wait)
    return True


def _apply_solver_elev(
    settings: ChatSettings,
    coach: CoachSession,
    cprof: AircraftCombatProfile,
    elev_pulses: int,
    stop: threading.Event,
) -> None:
    if elev_pulses == 0:
        return
    profile = Path(settings.dcs_dir)
    direction = "Up" if elev_pulses > 0 else "Down"
    if cprof.elev_query:
        tool, _ = _pick_dcs_step_tool(profile, coach.aircraft, f"{cprof.elev_query} - {direction}")
        if tool is None:
            tool, _ = _pick_dcs_step_tool(
                profile, coach.aircraft, f"{cprof.elev_query} {direction}"
            )
        if tool is not None:
            pulses = min(3, abs(elev_pulses))
            for idx in range(pulses):
                dcs_tools.execute(
                    settings, dcs_tools.command_id(tool), None, coach.aircraft, coach.session, stop
                )
                if idx + 1 < pulses:
                    stop.wait(0.28)
            return
    if cprof.elev_axis_bios:
        axis_tool, matched = _pick_dcs_step_tool(
            profile,
            coach.aircraft,
            cprof.elev_query or cprof.elev_axis_bios,
            want_value=True,
            bios_field=cprof.elev_axis_bios,
        )
        if axis_tool is not None and matched:
            val = "65535" if elev_pulses > 0 else "0"
            hold_s = min(0.95, 0.28 * abs(elev_pulses))
            catalog_actions._send(cprof.elev_axis_bios, val)
            stop.wait(hold_s)
            catalog_actions._send(cprof.elev_axis_bios, "32767")
            stop.wait(0.25)
