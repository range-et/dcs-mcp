# SPDX-License-Identifier: GPL-3.0-or-later
"""Modular Flight Engineer co-pilot assist and one-phrase power-mode executor."""

from __future__ import annotations

import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dcsctl.adapters import (
    auto_cms,
    catalog_actions,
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
from dcsctl.core.radar import (
    RadarEngagementPlan,
    RadarHardwareSpec,
    RadarIntent,
    RadarState,
    RadarTargetSpec,
    radar_spec_for_aircraft,
    score_radar_target,
    solve_radar_engagement,
)
from dcsctl.core.semantic_guard import is_destructive_request
from dcsctl.core.solvers import RadarGridState, step_radar_grid_search
from dcsctl.core.tactical import (
    compute_aspect,
    compute_bra,
    compute_radar_plan,
    is_ground_threat,
)

_GENERIC_QUERY_TOKENS = frozenset({"control", "mode", "switch", "both", "auto"})
_power_lock = threading.Lock()
_toggled_autothrottle: set[tuple[str, str]] = set()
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
        stt_lock_seq=("Target Management Switch - Up",),
        acm_vert_seq=(
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
            "Target Management Switch - Down",
        ),
        acm_wide_seq=(
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
            "Target Management Switch - Right",
        ),
        acm_helmet_seq=(
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
            "Target Management Switch - Up",
        ),
        lock_trigger_queries=("Target Management Switch - Right", "Target Management Switch - Up"),
        unlock_query="Target Management Switch - Down",
        elev_query="ANT ELEV Knob",
        weapons=(
            WeaponSlot("AMRAAM", ("120", "amraam"), "MSL STEP Button", 40.0),
            WeaponSlot(
                "Sidewinder",
                ("sidewinder", "aim-9", "aim_9", "9m", "9x", "9l"),
                "MSL STEP Button",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="DOGFIGHT/Missile Override Switch - DOGFIGHT",
        supports_tws_multitrack=True,
        power_opr_query="FCR Switch - FCR",
        power_opr_bios=("FCR_PWR_SW", 1),
        aa_mode_query="A-A Master Mode",
        tws_mode_query="Right MFD OSB 1",
        tws_requires_radar_page=True,
        cycle_ls_query="Target Management Switch - Right",
        max_radar_range_nm=80.0,
        gimbal_deg=60.0,
        has_hmd=True,
    ),
    "F-14B": AircraftCombatProfile(
        aircraft_family="F-14B",
        lock_bios_fields=(
            "PLT_SEAM_LOCK",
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
                "Phoenix", ("54", "phoenix"), "Weapon Selector Sparrow/Phoenix Missiles", 60.0
            ),
            WeaponSlot(
                "Sparrow",
                ("sparrow", "aim-7", "aim_7", "7m", "7f"),
                "Weapon Selector Sparrow/Phoenix Missiles",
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
        tws_lock_seq=("Radar RWS/TWS Mode Select", "Target Lock"),
        stt_lock_seq=("Target Lock",),
        acm_vert_seq=("(3) Close Air Combat Vertical Scan Mode",),
        acm_wide_seq=("(4) Close Air Combat Bore Mode",),
        acm_helmet_seq=("(5) Close Air Combat Helmet Mode",),
        lock_trigger_queries=("Target Lock",),
        unlock_query="Radar - Return To Search/NDTWS",
        elev_query="Scan Zone",
        weapons=(
            WeaponSlot(
                "BVR Missile",
                ("120", "amraam", "r-77", "r-27", "sparrow", "aim-7"),
                "Weapon Change",
                40.0,
            ),
            WeaponSlot(
                "IR Missile",
                ("sidewinder", "aim-9", "r-73", "r-60"),
                "Weapon Change",
                5.5,
                is_ir=True,
            ),
        ),
        gun_query="Cannon",
        supports_tws_multitrack=True,
        power_opr_query="Radar On/Off",
        aa_mode_query="(2) Beyond Visual Range Mode",
        tws_mode_query="Radar RWS/TWS Mode Select",
        tws_requires_radar_page=False,
        range_inc_query="Display Zoom In",
        range_dec_query="Display Zoom Out",
        cycle_ls_query="Target Lock",
        max_radar_range_nm=80.0,
        gimbal_deg=60.0,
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
    "F-5E-3_FC": "F-5E-3",
    "Su-27": "F-15C",
    "Su-33": "F-15C",
    "J-11A": "F-15C",
    "MiG-29A": "F-15C",
    "MiG-29S": "F-15C",
    "MiG-29G": "F-15C",
    "F-22A": "F-15C",
}


def combat_profile_for(aircraft: str) -> AircraftCombatProfile | None:
    """Resolve the declarative radar/weapon combat profile for any supported aircraft."""
    key = _COMBAT_PROFILE_ALIASES.get(aircraft, aircraft)
    return _COMBAT_PROFILES.get(key)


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


def _resolve_weapon_step_query(
    profile: Path,
    aircraft: str,
    query: str,
    radar_plan: dict[str, object] | None = None,
) -> str:
    cprof = combat_profile_for(aircraft)
    if cprof is None:
        return query
    wpn_queries = {slot.select_query for slot in cprof.weapons}
    if query not in wpn_queries:
        return query
    stores = _read_live_stores(profile)
    if not stores:
        return query
    active = radar_plan.get("active") if radar_plan else None
    rng = float(str(active.get("range_nm", 99.0))) if isinstance(active, dict) else 99.0
    return select_best_weapon_query(cprof, stores, rng, fallback_query=query)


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
    cprof = combat_profile_for(aircraft)
    if cprof is None or not cprof.weapons or not session or not stores:
        return None
    return profile, aircraft, session, stores, cprof


def check_winchester_weapon_switch(settings: ChatSettings, stop: threading.Event) -> str | None:
    """Auto-select the next onboard A/A weapon on ANY supported aircraft when a type hits 0."""
    live = None if stop.is_set() else _live_combat_stores(settings)
    if live is None:
        return None
    profile, aircraft, session, stores, cprof = live
    cur = _slot_presence(cprof, stores)
    key = (aircraft, session)
    with _power_lock:
        prev = _winchester_state.get(key)
        if prev is None:
            _winchester_state.clear()
            _winchester_state[key] = cur
            return None
        _winchester_state[key] = cur
    dropped = [
        slot.name
        for slot, had, has in zip(cprof.weapons, prev, cur, strict=True)
        if had and not has
    ]
    if not dropped:
        return None
    plan = _read_dcs_radar_plan(profile, 0)
    active = plan.get("active") if plan else None
    rng = float(str(active.get("range_nm", 99.0))) if isinstance(active, dict) else 99.0
    next_name, wpn_query = select_best_weapon(cprof, stores, rng)
    if not wpn_query or not _execute_profile_query(settings, aircraft, session, wpn_query, stop):
        return None
    if next_name == "Guns" or wpn_query == cprof.gun_query:
        return "Winchester missiles — Guns selected."
    return f"Winchester {'/'.join(dropped)} — switched to {next_name}."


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


def _format_active_diagnosis(plan: dict[str, object] | None, grid: RadarGridState) -> str:
    parts: list[str] = []
    if grid.tried_cells:
        parts.append(f"Solver cells: {', '.join(grid.tried_cells)}.")
    if plan:
        active = plan.get("active")
        if isinstance(active, dict):
            asp = str(active.get("aspect", "") or "")
            spd = active.get("speed_kt")
            if asp:
                asp_lbl = "DRAGGING (cold)" if asp == "DRAGGING" else asp
                parts.append(
                    f"Target aspect: {asp_lbl}" + (f" {spd} kt." if spd is not None else ".")
                )
        nt = str(plan.get("need_turn", "") or "").strip()
        if nt:
            parts.append(nt)
    return " ".join(parts)


def _execute_radar_cell(  # noqa: PLR0913 - declarative radar cell dispatcher
    settings: ChatSettings,
    coach: CoachSession,
    cprof: AircraftCombatProfile,
    action: dict[str, object],
    stop: threading.Event,
    *,
    rng: float,
    step_idx: int,
    is_live: bool,
    has_tws_ff: bool,
) -> tuple[str, bool]:
    mode = str(action.get("mode", "RWS"))
    elev_p = int(str(action.get("elev_pulses", 0)))
    if mode == "ACM" or rng <= 5.5 or coach.procedure_id == "bfm_dogfight":
        if step_idx == 0:
            seq = cprof.acm_vert_seq if rng <= 5.5 else (cprof.acm_wide_seq or cprof.acm_vert_seq)
        elif step_idx == 1:
            seq = (
                (cprof.acm_wide_seq or cprof.acm_helmet_seq or cprof.acm_vert_seq)
                if rng <= 5.5
                else (cprof.acm_vert_seq or cprof.acm_helmet_seq)
            )
        else:
            seq = cprof.acm_helmet_seq or cprof.acm_wide_seq or cprof.acm_vert_seq
        _run_profile_seq(settings, coach, seq, stop, is_live=is_live)
        lbl = (
            "Vertical VACQ Lock"
            if seq == cprof.acm_vert_seq
            else ("Wide WACQ 10 NM Lock" if seq == cprof.acm_wide_seq else "Helmet HACQ")
        )
        return lbl, False
    _ensure_bvr_scope(settings, coach, cprof, stop)
    if step_idx > 0 or elev_p != 0:
        _apply_solver_elev(settings, coach, cprof, elev_p, stop)
    use_tws = (
        step_idx == 0 and mode == "TWS" and has_tws_ff and rng > 10.5 and bool(cprof.tws_lock_seq)
    )
    seq = cprof.tws_lock_seq if use_tws else (cprof.stt_lock_seq or cprof.tws_lock_seq)
    if step_idx >= 2 and rng <= 10.5 and cprof.acm_wide_seq:
        seq = cprof.acm_wide_seq
        lbl = "Wide WACQ 10 NM Lock"
    else:
        lbl = "TWS AUTO Multi-Track (L&S + DT2)" if use_tws else "BVR AACQ Lock"
    _run_profile_seq(settings, coach, seq, stop, is_live=is_live, final_wait=0.55)
    return lbl, use_tws


def _handle_existing_radar_lock(  # noqa: PLR0913 - explicit lock-handoff state
    settings: ChatSettings,
    coach: CoachSession,
    cprof: AircraftCombatProfile,
    stop: threading.Event,
    *,
    rng: float,
    is_live: bool,
    has_tws_ff: bool,
) -> str | None:
    if coach.procedure_id == "lock_next_target":
        # Undesignate just ran in the prior step and LS_LOCK stayed 1 -> TWS stepped L&S!
        if not has_tws_ff and cprof.stt_lock_seq and rng > 5.5:
            _run_profile_seq(settings, coach, cprof.stt_lock_seq, stop, is_live=is_live)
            return "TWS L&S Stepped -> STT"
        return "TWS L&S Stepped"
    if coach.procedure_id in ("aa_lock", "bfm_dogfight") and cprof.unlock_query:
        # Pilot explicitly requested a fresh lock while locked on a stale/friendly/wrong track:
        # break the old lock first so we actively re-acquire the bandit in front of the nose!
        _execute_profile_query(settings, coach.aircraft, coach.session, cprof.unlock_query, stop)
        if is_live:
            stop.wait(0.25)
    return None


def _run_closed_loop_radar_lock(  # noqa: PLR0913 - unified closed-loop solver loop
    settings: ChatSettings,
    coach: CoachSession,
    profile: Path,
    cprof: AircraftCombatProfile,
    stop: threading.Event,
    *,
    target_index: int = 0,
    initial_plan: dict[str, object] | None = None,
) -> tuple[str, str]:
    """Run live closed-loop step_radar_grid_search driven by the declarative AircraftCombatProfile."""
    has_aa_radar = capabilities_for_aircraft(coach.aircraft).aa_radar != "none"
    is_live = dcs_runtime.fresh_bridge_status(profile, 3.0) is not None
    can_observe_lock = bool(coach.session and cprof.lock_bios_fields)
    init_act = initial_plan.get("active") if initial_plan else None
    init_rng = float(str(init_act.get("range_nm", 0.0))) if isinstance(init_act, dict) else 0.0
    max_iters = 4 if (is_live and can_observe_lock and init_rng <= 45.0) else 1
    has_tws_ff = _profile_has_tws_fire_and_forget(cprof, _read_live_stores(profile))
    grid = RadarGridState(target_index=target_index)
    last_plan = initial_plan
    final_label = ""
    for step_idx in range(max_iters):
        if stop.is_set():
            break
        plan = (
            (_read_dcs_radar_plan(profile, target_index) or last_plan)
            if (is_live and step_idx > 0)
            else (last_plan or _read_dcs_radar_plan(profile, target_index))
        )
        if plan is not None:
            last_plan = plan
        act_d = last_plan.get("active") if last_plan else None
        rng = float(str(act_d.get("range_nm", 99.0))) if isinstance(act_d, dict) else 99.0
        if step_idx == 0 and read_aircraft_lock_state(profile, coach.aircraft, coach.session):
            early = _handle_existing_radar_lock(
                settings,
                coach,
                cprof,
                stop,
                rng=rng,
                is_live=is_live,
                has_tws_ff=has_tws_ff,
            )
            if early is not None:
                final_label = early
                break
        action, grid = step_radar_grid_search(
            last_plan or {"count": 0},
            grid,
            locked=False,
            has_aa_radar=has_aa_radar,
        )
        act_kind = str(action.get("action", ""))
        if act_kind in ("no_radar", "exhausted", "locked"):
            final_label = str(action.get("diagnosis", act_kind))
            break
        if act_kind == "search_sweep":
            ok_sw = _run_profile_seq(settings, coach, cprof.stt_lock_seq, stop, is_live=is_live)
            final_label = "Radar Search Sweep" if ok_sw else "No airborne hostiles detected."
            break
        if act_kind == "turn_to_gimbal":
            if cprof.acm_helmet_seq and rng <= 15.0:
                _run_profile_seq(settings, coach, cprof.acm_helmet_seq, stop, is_live=is_live)
                final_label = "Helmet HACQ"
            else:
                final_label = str(action.get("diagnosis", "Outside gimbal"))
            break
        final_label, stop_tws = _execute_radar_cell(
            settings,
            coach,
            cprof,
            action,
            stop,
            rng=rng,
            step_idx=step_idx,
            is_live=is_live,
            has_tws_ff=has_tws_ff,
        )
        if stop_tws or (
            can_observe_lock and read_aircraft_lock_state(profile, coach.aircraft, coach.session)
        ):
            break
    return final_label or "Radar Acquisition", _format_active_diagnosis(last_plan, grid)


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
    cprof = combat_profile_for(coach.aircraft)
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
        label, diag = _run_closed_loop_radar_lock(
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
    cprof = combat_profile_for(coach.aircraft)
    if (
        sim == "dcs"
        and is_radar
        and profile is not None
        and cprof is not None
        and cprof.lock_bios_fields
        and coach.session
    ):
        if read_aircraft_lock_state(profile, coach.aircraft, coach.session):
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
    """Execute all remaining steps of a checklist automatically with telemetry skip & closed-loop radar solver."""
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
        radar_plan = _read_dcs_radar_plan(profile, t_idx)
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


_HMS_PREFIXES = ("Su-27", "Su-33", "MiG-29", "J-11")
_WEAPON_CLASS_TOKENS: dict[str, tuple[str, ...]] = {
    "fox3": ("120", "amraam", "54", "phoenix", "77"),
    "fox1": ("aim-7", "aim_7", "sparrow", "r-27"),
    "ir": ("aim-9", "aim_9", "sidewinder", "r-73", "r-60"),
}


def _aircraft_has_hmd(aircraft: str, cprof: AircraftCombatProfile | None) -> bool:
    return bool(cprof and cprof.has_hmd) or aircraft.startswith(_HMS_PREFIXES)


def _weapon_matches_class(active_weapon: str, desired_class: str) -> bool:
    aw = active_weapon.lower()
    return bool(aw) and any(tok in aw for tok in _WEAPON_CLASS_TOKENS.get(desired_class, ()))


def _stores_capabilities(
    cprof: AircraftCombatProfile | None, stores: str
) -> tuple[bool, bool, bool]:
    if cprof is None or not cprof.weapons:
        return True, False, True
    if not stores:
        has_f3 = any(not s.is_ir and not s.needs_stt for s in cprof.weapons)
        has_f1 = any(not s.is_ir and s.needs_stt for s in cprof.weapons)
        has_ir = any(s.is_ir for s in cprof.weapons)
        return has_f3, has_f1, has_ir
    pres = _slot_presence(cprof, stores)
    has_f3 = any(
        not s.is_ir and not s.needs_stt and h for s, h in zip(cprof.weapons, pres, strict=True)
    )
    has_f1 = any(
        not s.is_ir and s.needs_stt and h for s, h in zip(cprof.weapons, pres, strict=True)
    )
    has_ir = any(s.is_ir and h for s, h in zip(cprof.weapons, pres, strict=True))
    return has_f3, has_f1, has_ir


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


def _status_own_kinematics(status: dict[str, str]) -> tuple[float, float, int]:
    raw_alt = status.get("flight.altitude_msl_m") or status.get("flight.altitude_agl_m") or "0"
    raw_spd = status.get("flight.tas_mps") or status.get("flight.ias_mps") or ""
    raw_hdg = status.get("flight.self.Heading") or "0"
    try:
        alt_ft = float(raw_alt) * 3.28084
        if not math.isfinite(alt_ft):
            alt_ft = 0.0
    except ValueError:
        alt_ft = 0.0
    try:
        spd_kt = float(raw_spd) * 1.94384 if raw_spd else 350.0
        if not math.isfinite(spd_kt) or spd_kt < 50.0:
            spd_kt = 350.0
    except ValueError:
        spd_kt = 350.0
    try:
        hdg_deg = round(math.degrees(float(raw_hdg))) % 360
    except ValueError:
        hdg_deg = 0
    return alt_ft, spd_kt, hdg_deg


def _camera_bearing_deg(status: dict[str, str], fallback_hdg: int) -> int:
    try:
        xx = float(status.get("flight.cam.xx", ""))
        xz = float(status.get("flight.cam.xz", ""))
        if math.isfinite(xx) and math.isfinite(xz) and (xx != 0.0 or xz != 0.0):
            return round(math.degrees(math.atan2(xz, xx))) % 360
    except ValueError:
        pass
    return fallback_hdg


def _match_gaze_contact(
    contact: Any,
    range_nm: float,
    gaze_air: list[Any],
    used: set[int],
    *,
    exact_only: bool = False,
) -> tuple[bool, str, float | None]:
    cn = str(contact.name).strip().lower()
    ut = str(contact.type_name).strip().lower()
    for idx, g in enumerate(gaze_air):
        if idx not in used and g.name and g.name.strip().lower() == cn:
            used.add(idx)
            return True, g.obj_id, g.look_deg
    if exact_only:
        return False, "", None
    best = min(
        (
            (abs(g.range_nm - range_nm), idx, g)
            for idx, g in enumerate(gaze_air)
            if idx not in used
            and g.unit_type
            and g.unit_type.strip().lower() == ut
            and abs(g.range_nm - range_nm) <= 3.0
        ),
        key=lambda item: item[0],
        default=None,
    )
    if best is not None:
        used.add(best[1])
        return True, best[2].obj_id, best[2].look_deg
    return False, "", None


def _collect_all_air_contacts(profile: Path, status: dict[str, str]) -> tuple[dict[str, Any], ...]:
    loaded = world_state._load_fresh_tactical_snapshot(profile, status)
    if loaded is None:
        return ()
    snap, ox, oz, oh = loaded
    out: list[dict[str, Any]] = []
    for c in snap.contacts:
        if is_ground_threat(c):
            continue
        bra = compute_bra(ox, oz, oh, c.x, c.y, c.z)
        asp = compute_aspect(ox, oz, c.x, c.z, c.vx, c.vz)
        is_friendly = (
            snap.own_coalition in (1, 2)
            and c.coalition in (1, 2)
            and c.coalition == snap.own_coalition
        )
        out.append(
            {
                "name": c.name or c.type_name,
                "unit_type": c.type_name,
                "is_friendly": is_friendly,
                "range_nm": round(float(bra["range_nm"]), 1),
                "clock": int(bra["clock"]),
                "alt_ft": round(float(bra["altitude_ft"])),
                "aspect": str(asp["aspect"]),
                "speed_kt": int(str(asp["speed_kt"])),
            }
        )
    return tuple(out)


def _collect_radar_targets(
    profile: Path,
    status: dict[str, str],
    spec: RadarHardwareSpec,
    *,
    prefer_gaze: bool = True,
) -> tuple[RadarTargetSpec, ...]:
    own_alt_ft, own_spd_kt, own_hdg = _status_own_kinematics(status)
    gaze_air = list(world_state._parse_dcs_hostile_gaze(status)) if prefer_gaze else []
    used_gaze: set[int] = set()
    specs: list[RadarTargetSpec] = []
    loaded = world_state._load_fresh_tactical_snapshot(profile, status)
    if loaded is not None:
        snap, ox, oz, oh = loaded
        air_contacts = [
            c
            for c in snap.contacts
            if not is_ground_threat(c)
            and (
                snap.own_coalition not in (1, 2)
                or (c.coalition in (1, 2) and c.coalition != snap.own_coalition)
            )
        ]
        exact_hits: dict[int, tuple[bool, str, float | None]] = {
            i: _match_gaze_contact(c, 0.0, gaze_air, used_gaze, exact_only=True)
            for i, c in enumerate(air_contacts)
        }
        for i, c in enumerate(air_contacts):
            bra = compute_bra(ox, oz, oh, c.x, c.y, c.z)
            rng_nm = float(bra["range_nm"])
            brg_deg = round(float(bra["bearing_deg"])) % 360
            rel_deg = round(((float(bra["bearing_deg"]) - oh + 540.0) % 360.0) - 180.0)
            clk = int(bra["clock"])
            alt_ft = round(float(bra["altitude_ft"]))
            asp = compute_aspect(ox, oz, c.x, c.z, c.vx, c.vz)
            from_gaze, gaze_oid, gaze_deg = exact_hits[i]
            if not from_gaze:
                from_gaze, gaze_oid, gaze_deg = _match_gaze_contact(c, rng_nm, gaze_air, used_gaze)
            specs.append(
                score_radar_target(
                    c.name or c.type_name,
                    c.type_name,
                    gaze_oid or c.name,
                    rng_nm,
                    brg_deg,
                    rel_deg,
                    clk,
                    alt_ft,
                    own_alt_ft,
                    aspect=str(asp["aspect"]),
                    speed_kt=int(str(asp["speed_kt"])),
                    own_spd_kt=own_spd_kt,
                    from_gaze=from_gaze,
                    look_deg=gaze_deg,
                    spec=spec,
                )
            )
    cam_brg = _camera_bearing_deg(status, own_hdg)
    cam_rel = ((cam_brg - own_hdg + 540) % 360) - 180
    cam_clk = int((cam_rel % 360 + 15) // 30) or 12
    for idx, g in enumerate(gaze_air):
        if idx in used_gaze:
            continue
        specs.append(
            score_radar_target(
                g.name or g.unit_type,
                g.unit_type,
                g.obj_id or g.name,
                g.range_nm,
                cam_brg,
                cam_rel,
                cam_clk,
                round(g.alt_ft) if g.alt_ft is not None else round(own_alt_ft),
                own_alt_ft,
                aspect=g.aspect,
                speed_kt=round(g.speed_kt) if g.speed_kt is not None else 0,
                own_spd_kt=own_spd_kt,
                from_gaze=True,
                look_deg=g.look_deg,
                spec=spec,
            )
        )
    return tuple(specs)


@dataclass(frozen=True)
class _RadarExecCtx:
    settings: ChatSettings
    profile: Path
    aircraft: str
    session: str
    cprof: AircraftCombatProfile
    spec: RadarHardwareSpec
    before: RadarState
    plan: RadarEngagementPlan
    stores: str
    stop: threading.Event
    is_live: bool = False
    airborne: bool = True


def _send_range_steps(rc: _RadarExecCtx, query: str, steps: int) -> int:
    sent = 0
    for idx in range(steps):
        if _execute_profile_query(rc.settings, rc.aircraft, rc.session, query, rc.stop):
            sent += 1
        if rc.is_live and idx + 1 < steps:
            rc.stop.wait(0.28)
    return sent


def _apply_range_delta(rc: _RadarExecCtx, cur: RadarState | None = None) -> str:
    st = cur if cur is not None else rc.before
    scales = rc.spec.range_scales_nm or (10, 20, 40, 80, 160)
    rsteps = (
        (scales.index(rc.plan.desired_range_nm) - scales.index(st.range_scale_nm))
        if (st.range_scale_nm in scales and rc.plan.desired_range_nm in scales)
        else rc.plan.range_delta_steps
    )
    if rc.cprof.range_presets:
        preset_nm, preset_q = next(
            ((nm, q) for nm, q in rc.cprof.range_presets if nm >= rc.plan.desired_range_nm),
            rc.cprof.range_presets[-1],
        )
        if st.range_scale_nm != preset_nm and _execute_profile_query(
            rc.settings, rc.aircraft, rc.session, preset_q, rc.stop
        ):
            return f"Range {preset_nm} NM"
        return ""
    if rsteps == 0:
        return ""
    if rc.cprof.tws_requires_radar_page and st.radar_page_visible is not True:
        return ""
    q = rc.cprof.range_inc_query if rsteps > 0 else rc.cprof.range_dec_query
    if not q:
        return ""
    steps = min(4, abs(rsteps))
    sent = _send_range_steps(rc, q, steps)
    if (
        sent
        and rc.is_live
        and rsteps > 0
        and st.range_scale_nm == 10
        and rc.cprof.aircraft_family == "FA-18C_hornet"
        and rc.cprof.unlock_query
        and rc.plan.desired_mode not in ("HACQ", "ACM")
    ):
        chk = _refresh_live_radar(rc, st)
        if chk.range_scale_nm == 10 and _execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
        ):
            _refresh_live_radar(rc, chk)
            _send_range_steps(rc, q, steps)
    return f"Range {rc.plan.desired_range_nm} NM" if sent else ""


def _apply_state_aware_elev(rc: _RadarExecCtx) -> str:
    if rc.plan.target is None or rc.plan.elev_delta_deg is None:
        return ""
    sess_key = (rc.aircraft, rc.session)
    est_cur = 0.0
    if rc.plan.elev_relative_unknown:
        with _power_lock:
            est_cur = _radar_est_elev_deg.get(sess_key, 0.0)
        eff_delta = rc.plan.elev_delta_deg - est_cur
    else:
        eff_delta = rc.plan.elev_delta_deg
    if abs(eff_delta) <= 2.5:
        return ""
    raw_p = round(eff_delta / 6.0)
    pulses = max(-3, min(3, raw_p)) if raw_p != 0 else (1 if eff_delta > 0 else -1)
    coach_stub = CoachSession(
        procedure_id="aa_lock",
        title="Radar",
        aircraft=rc.aircraft,
        session=rc.session,
        mode="auto",
    )
    _apply_solver_elev(rc.settings, coach_stub, rc.cprof, pulses, rc.stop)
    if rc.plan.elev_relative_unknown:
        with _power_lock:
            if len(_radar_est_elev_deg) >= 64:
                _radar_est_elev_deg.clear()
            _radar_est_elev_deg[sess_key] = max(-55.0, min(55.0, est_cur + pulses * 6.0))
    return f"Elev {eff_delta:+.1f} deg"


def _apply_az_zone_delta(rc: _RadarExecCtx) -> str:
    if rc.plan.desired_az_zone not in ("LEFT", "RIGHT"):
        return ""
    q = "Scan Zone Left" if rc.plan.desired_az_zone == "LEFT" else "Scan Zone Right"
    if _execute_profile_query(rc.settings, rc.aircraft, rc.session, q, rc.stop):
        return f"Az {rc.plan.desired_az_zone}"
    return ""


def _refresh_live_radar(rc: _RadarExecCtx, cur: RadarState) -> RadarState:
    if not rc.is_live:
        return cur
    rc.stop.wait(0.28)
    refreshed = world_state.read_live_radar_state(rc.profile)
    return refreshed if refreshed.source else cur


_MASTER_ARM_BIND_QUERIES: dict[str, str] = {
    "FA-18C_hornet": "Master Arm Switch - ARM",
    "F-16C_50": "MASTER ARM Switch - MASTER ARM",
    "F-14B": "Master arm on and cover open",
}


def _maybe_auto_arm_master(rc: _RadarExecCtx) -> str:
    if not rc.airborne or rc.before.master_arm != "SAFE":
        return ""
    bind_q = _MASTER_ARM_BIND_QUERIES.get(rc.cprof.aircraft_family, "Master Arm Switch - ARM")
    if _execute_profile_query(rc.settings, rc.aircraft, rc.session, bind_q, rc.stop):
        return "Master Arm hot"
    bf = "MASTER_ARM_SW" if rc.cprof.aircraft_family in ("FA-18C_hornet", "F-16C_50") else ""
    bv = 2 if rc.cprof.aircraft_family == "F-16C_50" else 1
    if bf and _execute_bios_or_query(
        rc.settings,
        rc.aircraft,
        rc.session,
        "",
        rc.stop,
        bios_field=bf,
        bios_value=bv,
    ):
        return "Master Arm hot"
    return ""


_ACM_MODE_LABELS = frozenset({"ACM", "HACQ", "WACQ", "VACQ", "BST", "PAL", "VSL"})


def _maybe_exit_acm_for_bvr(rc: _RadarExecCtx, cur: RadarState) -> tuple[str, RadarState]:
    if rc.plan.desired_mode in ("HACQ", "ACM") or not rc.cprof.unlock_query or cur.locked:
        return "", cur
    sess_key = (rc.aircraft, rc.session)
    with _power_lock:
        tracked_acm = sess_key in _radar_in_acm
    if not tracked_acm and cur.mode.upper() not in _ACM_MODE_LABELS:
        return "", cur
    if _execute_profile_query(rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop):
        with _power_lock:
            _radar_in_acm.discard(sess_key)
            _radar_est_elev_deg.pop(sess_key, None)
        return "Exit ACM", _refresh_live_radar(rc, cur)
    return "", cur


def _maybe_enter_tws(rc: _RadarExecCtx, cur: RadarState) -> tuple[str, RadarState]:
    if (
        rc.plan.desired_mode == "TWS"
        and not cur.mode.upper().startswith("TWS")
        and rc.cprof.tws_mode_query
        and (not rc.cprof.tws_requires_radar_page or cur.radar_page_visible is True)
        and _execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.tws_mode_query, rc.stop
        )
    ):
        cur = _refresh_live_radar(rc, cur)
        if rc.cprof.aircraft_family == "FA-18C_hornet":
            _execute_profile_query(rc.settings, rc.aircraft, rc.session, "Right MDI PB 13", rc.stop)
            cur = _refresh_live_radar(rc, cur)
        return "TWS", cur
    return "", cur


def _maybe_select_weapon(rc: _RadarExecCtx, cur: RadarState) -> tuple[str, RadarState]:
    if rc.plan.target is None or _weapon_matches_class(
        cur.active_weapon, rc.plan.desired_weapon_class
    ):
        return "", cur
    wpn_name, wpn_q = select_best_weapon(rc.cprof, rc.stores, rc.plan.target.range_nm)
    if wpn_q and _execute_profile_query(rc.settings, rc.aircraft, rc.session, wpn_q, rc.stop):
        with _power_lock:
            _radar_est_elev_deg.pop((rc.aircraft, rc.session), None)
        return wpn_name or wpn_q, _refresh_live_radar(rc, cur)
    return "", cur


def _prepare_radar_state_delta(rc: _RadarExecCtx) -> list[str]:
    notes: list[str] = []
    if rc.before.power in ("off", "stby") and (
        rc.cprof.power_opr_query or rc.cprof.power_opr_bios[0]
    ):
        bf, bv = rc.cprof.power_opr_bios
        if _execute_bios_or_query(
            rc.settings,
            rc.aircraft,
            rc.session,
            rc.cprof.power_opr_query,
            rc.stop,
            bios_field=bf,
            bios_value=bv if bf else None,
        ):
            notes.append("Radar OPR")
    if (
        rc.before.master_mode
        and rc.before.master_mode != "A/A"
        and rc.cprof.aa_mode_query
        and _execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.aa_mode_query, rc.stop
        )
    ):
        notes.append("Mode A/A")
    if arm_note := _maybe_auto_arm_master(rc):
        notes.append(arm_note)
    if (
        rc.plan.desired_mode == "HACQ"
        and rc.before.hmd_on is False
        and rc.cprof.hmd_bios_field
        and _execute_bios_or_query(
            rc.settings,
            rc.aircraft,
            rc.session,
            "",
            rc.stop,
            bios_field=rc.cprof.hmd_bios_field,
            bios_value=45000,
        )
    ):
        notes.append("HMD ON")
    cur = rc.before
    for step_fn in (_maybe_exit_acm_for_bvr, _maybe_select_weapon, _maybe_enter_tws):
        step_note, cur = step_fn(rc, cur)
        if step_note:
            notes.append(step_note)
    if rng_note := _apply_range_delta(rc, cur):
        notes.append(rng_note)
    if rc.plan.desired_mode not in ("HACQ", "ACM"):
        if az_note := _apply_az_zone_delta(rc):
            notes.append(az_note)
        if elev_note := _apply_state_aware_elev(rc):
            notes.append(elev_note)
    return notes


def _target_locked_matches(after: RadarState, target: RadarTargetSpec) -> bool:
    if not after.locked:
        return False
    if after.locked_target_id and target.obj_id and after.locked_target_id == target.obj_id:
        return True
    return after.locked_alt_ft is not None and abs(after.locked_alt_ft - target.alt_ft) <= 1500


def _wvr_submode_sequences(rc: _RadarExecCtx) -> tuple[tuple[tuple[str, ...], str], ...]:
    sub = rc.plan.desired_acm_submode
    cp = rc.cprof
    if cp.aircraft_family == "F-14B":
        if sub == "VSL_HI":
            res: tuple[tuple[tuple[str, ...], str], ...] = (
                (("Target designate up / VSL HI",), "VSL HI"),
                (cp.acm_wide_seq, "PAL"),
            )
        elif sub == "VSL_LO":
            res = (
                (("Target designate down / VSL LO",), "VSL LO"),
                (cp.acm_wide_seq, "PAL"),
            )
        else:
            res = ((cp.acm_wide_seq, "PAL"), (("Target designate up / VSL HI",), "VSL HI"))
    elif cp.aircraft_family == "F-5E-3":
        res = (
            ((cp.acm_helmet_seq, "DG Gun Lock"), (cp.acm_vert_seq, "DM Missile Lock"))
            if sub == "DG"
            else ((cp.acm_vert_seq, "DM Missile Lock"), (cp.stt_lock_seq, "MSL ACQ"))
        )
    elif rc.plan.desired_mode == "HACQ" or sub in ("HACQ", "HMS", "BORE"):
        allow_vert = rc.plan.target is None or rc.plan.target.range_nm <= (
            rc.spec.acm_vert_range_nm + 0.5
        )
        res = (
            (
                (cp.acm_helmet_seq, sub or "Helmet HACQ"),
                (cp.acm_wide_seq, "Wide ACM"),
                (cp.acm_vert_seq, "Vertical ACM"),
            )
            if allow_vert
            else ((cp.acm_helmet_seq, sub or "Helmet HACQ"), (cp.acm_wide_seq, "Wide ACM"))
        )
    elif sub in ("WACQ", "HUD", "PAL"):
        allow_vert = rc.plan.target is None or rc.plan.target.range_nm <= (
            rc.spec.acm_vert_range_nm + 0.5
        )
        res = (
            (
                (cp.acm_wide_seq, sub),
                (cp.acm_vert_seq, "Vertical ACM"),
                (cp.acm_helmet_seq, "Helmet ACM"),
            )
            if allow_vert
            else ((cp.acm_wide_seq, sub), (cp.acm_helmet_seq, "Helmet ACM"))
        )
    else:
        allow_vert = rc.plan.target is None or rc.plan.target.range_nm <= (
            rc.spec.acm_vert_range_nm + 0.5
        )
        res = (
            (
                (cp.acm_vert_seq, sub or "Vertical ACM"),
                (cp.acm_wide_seq, "Wide ACM"),
                (cp.acm_helmet_seq, "Helmet ACM"),
            )
            if allow_vert
            else ((cp.acm_wide_seq, "Wide ACM"), (cp.acm_helmet_seq, "Helmet ACM"))
        )
    return res


def _acquire_wvr_with_plan(rc: _RadarExecCtx, coach_stub: CoachSession) -> list[str]:
    if rc.before.locked and not rc.plan.already_on_target and rc.cprof.unlock_query:
        _execute_profile_query(rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop)
        if rc.is_live:
            rc.stop.wait(0.2)
    sess_key = (rc.aircraft, rc.session)
    with _power_lock:
        if len(_radar_in_acm) >= 64:
            _radar_in_acm.clear()
        _radar_in_acm.add(sess_key)
    tried: list[str] = []
    locked_now = False
    for seq, lbl in _wvr_submode_sequences(rc):
        if not seq or lbl in tried:
            continue
        _run_profile_seq(rc.settings, coach_stub, seq, rc.stop, is_live=rc.is_live, final_wait=0.85)
        tried.append(lbl)
        if not rc.is_live:
            break
        if world_state.read_live_radar_state(rc.profile).locked:
            locked_now = True
            break
    if (
        rc.is_live
        and not locked_now
        and rc.cprof.aircraft_family == "FA-18C_hornet"
        and rc.plan.target is not None
        and rc.plan.target.range_nm > 5.0
        and rc.cprof.unlock_query
        and rc.cprof.stt_lock_seq
    ):
        _execute_profile_query(rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop)
        with _power_lock:
            _radar_in_acm.discard(sess_key)
            _radar_est_elev_deg.pop(sess_key, None)
        rc.stop.wait(0.28)
        _run_profile_seq(
            rc.settings, coach_stub, rc.cprof.stt_lock_seq, rc.stop, is_live=True, final_wait=0.6
        )
        tried.append("AACQ Fallback")
    return tried


def _acquire_with_plan(rc: _RadarExecCtx) -> list[str]:
    if rc.plan.target is None or not rc.plan.has_solution:
        return []
    needs_stt_upgrade = (
        rc.before.go_stt and rc.plan.desired_weapon_class == "fox1" and rc.plan.intent != "all_tws"
    )
    if rc.plan.already_on_target and rc.plan.intent != "all_tws" and not needs_stt_upgrade:
        return ["Already locked on target"]
    coach_stub = CoachSession(
        procedure_id="aa_lock",
        title="Radar",
        aircraft=rc.aircraft,
        session=rc.session,
        mode="auto",
    )
    if rc.plan.already_on_target and needs_stt_upgrade and rc.cprof.stt_lock_seq:
        _run_profile_seq(
            rc.settings,
            coach_stub,
            rc.cprof.stt_lock_seq,
            rc.stop,
            is_live=rc.is_live,
            final_wait=0.5,
        )
        return ["STT Upgrade"]
    if rc.plan.desired_mode == "TWS":
        needs_hard_lock = rc.plan.desired_weapon_class == "fox1" and rc.plan.intent != "all_tws"
        seq = rc.cprof.stt_lock_seq if needs_hard_lock else rc.cprof.tws_lock_seq
        if (
            (needs_hard_lock or rc.cprof.aircraft_family != "FA-18C_hornet")
            and (not rc.before.locked or needs_stt_upgrade)
            and seq
            and seq[0] != rc.cprof.tws_mode_query
        ):
            _run_profile_seq(
                rc.settings, coach_stub, seq, rc.stop, is_live=rc.is_live, final_wait=0.5
            )
            lbl = "STT Lock" if needs_hard_lock else "TWS Multi-Track"
        else:
            lbl = "TWS Multi-Track" if rc.cprof.aircraft_family == "FA-18C_hornet" else "TWS Active"
        return [lbl]
    if rc.plan.desired_mode in ("HACQ", "ACM"):
        return _acquire_wvr_with_plan(rc, coach_stub)
    if rc.before.locked and not rc.plan.already_on_target and rc.cprof.unlock_query:
        _execute_profile_query(rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop)
        if rc.is_live:
            rc.stop.wait(0.25)
    seq = (
        ("jester:stt_enemy_ahead", "jester:toggle_pd_pstt")
        if (rc.plan.desired_mode == "P-STT" and rc.cprof.aircraft_family == "F-14B")
        else (rc.cprof.stt_lock_seq or rc.cprof.tws_lock_seq)
    )
    if seq:
        _run_profile_seq(rc.settings, coach_stub, seq, rc.stop, is_live=rc.is_live, final_wait=0.5)
    return [f"Acquire {rc.plan.desired_mode}"] if seq else []


def _cycle_with_plan(rc: _RadarExecCtx, *, prefer_gaze: bool) -> list[str]:
    tgt = rc.plan.target
    if tgt is None or not rc.plan.has_solution:
        return []
    coach_stub = CoachSession(
        procedure_id="lock_next_target",
        title="Radar",
        aircraft=rc.aircraft,
        session=rc.session,
        mode="auto",
    )
    if (
        prefer_gaze
        and tgt.from_gaze
        and rc.spec.has_hmd
        and tgt.range_nm <= rc.spec.hacq_range_nm
        and rc.cprof.acm_helmet_seq
    ):
        if rc.before.locked and rc.cprof.unlock_query:
            _execute_profile_query(
                rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
            )
            if rc.is_live:
                rc.stop.wait(0.2)
        _run_profile_seq(
            rc.settings,
            coach_stub,
            rc.cprof.acm_helmet_seq,
            rc.stop,
            is_live=rc.is_live,
            final_wait=0.45,
        )
        return ["Helmet HACQ -> gazed bandit"]
    if rc.cprof.aircraft_family == "F-14B":
        slot = next(
            (i + 1 for i, c in enumerate(rc.plan.cone_targets) if c.name == tgt.name),
            1,
        )
        q = f"jester:radar_track_{slot}" if 1 <= slot <= 8 else rc.cprof.cycle_ls_query
        if _execute_profile_query(rc.settings, rc.aircraft, rc.session, q, rc.stop):
            return [f"Jester Track #{slot}"]
        return []
    if not rc.cprof.cycle_ls_query:
        return []
    max_steps = (
        min(4, max(1, len(rc.plan.cone_targets)))
        if (
            prefer_gaze
            and tgt.from_gaze
            and rc.is_live
            and (rc.before.locked_target_id or rc.before.locked_alt_ft)
        )
        else 1
    )
    stepped = 0
    for _ in range(max_steps):
        if not _execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.cycle_ls_query, rc.stop
        ):
            break
        stepped += 1
        if rc.is_live:
            rc.stop.wait(0.25)
            if _target_locked_matches(world_state.read_live_radar_state(rc.profile), tgt):
                break
    return [f"TWS L&S step x{stepped}" if stepped > 1 else "TWS L&S stepped"] if stepped else []


def _drop_radar_lock(
    settings: ChatSettings,
    *,
    aircraft: str,
    session: str,
    cprof: AircraftCombatProfile | None,
    stop: threading.Event,
) -> str:
    profile = Path(settings.dcs_dir)
    before = world_state.read_live_radar_state(profile)
    is_live = dcs_runtime.fresh_bridge_status(profile, 3.0) is not None
    if (
        cprof is not None
        and cprof.aircraft_family == "FA-18C_hornet"
        and before.mode.upper().startswith("TWS")
        and before.radar_page_visible is True
        and cprof.tws_mode_query
    ):
        _execute_profile_query(settings, aircraft, session, cprof.tws_mode_query, stop)
        if is_live:
            stop.wait(0.28)
    queries = (
        (cprof.unlock_query,)
        if (cprof is not None and cprof.unlock_query)
        else ("Undesignate", "Return To Search", "Break Lock")
    )
    sent = next(
        (q for q in queries if q and _execute_profile_query(settings, aircraft, session, q, stop)),
        "",
    )
    with _power_lock:
        _last_radar_target.pop((aircraft, session), None)
        _radar_est_elev_deg.pop((aircraft, session), None)
        _radar_in_acm.discard((aircraft, session))
    if not sent:
        return f"No radar unlock/undesignate control found for {aircraft}."
    if is_live:
        stop.wait(0.25)
    after = world_state.read_live_radar_state(profile)
    mode_txt = f" ({after.mode})" if after.mode else ""
    if not after.locked:
        return f"Lock dropped{mode_txt}."
    return f"Undesignate sent{mode_txt} — TWS track still active."


def _match_locked_contact(
    after: RadarState, all_air_contacts: tuple[dict[str, Any], ...]
) -> dict[str, Any] | None:
    if not all_air_contacts or (after.locked_range_nm is None and after.locked_alt_ft is None):
        return None
    best: tuple[float, dict[str, Any]] | None = None
    for c in all_air_contacts:
        err = 0.0
        if after.locked_range_nm is not None:
            r_diff = abs(float(c["range_nm"]) - after.locked_range_nm)
            if r_diff > 2.5:
                continue
            err += r_diff / 2.5
        if after.locked_alt_ft is not None:
            a_diff = abs(int(c["alt_ft"]) - after.locked_alt_ft)
            if a_diff > 2500:
                continue
            err += a_diff / 2500.0
        if best is None or err < best[0]:
            best = (err, c)
    return best[1] if best is not None else None


def _locked_wez_suffix(plan: RadarEngagementPlan, after: RadarState, disp_rng: float) -> str:
    parts: list[str] = []
    if after.active_weapon:
        parts.append(f"{after.active_weapon} ready")
    if after.go_stt and plan.desired_weapon_class == "fox1" and not after.shoot_cue:
        parts.append("TWS soft track — needs STT for Sparrow")
    elif (
        after.locked_rmax_nm is not None
        and disp_rng > after.locked_rmax_nm + 0.3
        and not after.shoot_cue
    ):
        parts.append(f"outside {after.locked_rmax_nm:.1f} mi RMAX — close in")
    return (" " + "; ".join(parts) + ".") if parts else ""


def _format_locked_outcome(  # noqa: PLR0913 - structured lock readback formatter
    plan: RadarEngagementPlan,
    tgt: RadarTargetSpec,
    after: RadarState,
    arm_txt: str,
    head: str,
    *,
    all_air_contacts: tuple[dict[str, Any], ...],
) -> str:
    soft_tws = after.go_stt and plan.desired_weapon_class == "fox1" and not after.shoot_cue
    cue = "Shoot cue! Locked" if after.shoot_cue else ("TWS tracking" if soft_tws else "Locked")
    has_live_metrics = after.locked_range_nm is not None or after.locked_alt_ft is not None
    if not (has_live_metrics and all_air_contacts):
        wez = _locked_wez_suffix(plan, after, tgt.range_nm)
        return f"{cue} {head}.{arm_txt}{wez}"
    matched = _match_locked_contact(after, all_air_contacts)
    if matched is None:
        rng_s = (
            f"{after.locked_range_nm:.1f} miles"
            if after.locked_range_nm is not None
            else "unknown range"
        )
        alt_s = f", {after.locked_alt_ft} ft" if after.locked_alt_ft is not None else ""
        wez = _locked_wez_suffix(
            plan,
            after,
            after.locked_range_nm if after.locked_range_nm is not None else tgt.range_nm,
        )
        return (
            f"{cue} unidentified contact at {rng_s}{alt_s} "
            f"(not {tgt.unit_type} at {tgt.range_nm:.1f} miles).{arm_txt}{wez}"
        )
    disp_rng = (
        after.locked_range_nm if after.locked_range_nm is not None else float(matched["range_nm"])
    )
    disp_alt = after.locked_alt_ft if after.locked_alt_ft is not None else int(matched["alt_ft"])
    if matched["is_friendly"]:
        return (
            f"WARNING — locked friendly {matched['unit_type']} at "
            f"{disp_rng:.1f} miles, {disp_alt} ft! Say 'drop lock' to undesignate.{arm_txt}"
        )
    m_asp = str(matched["aspect"]).lower() if matched["aspect"] else "unknown aspect"
    m_head = (
        f"{matched['unit_type']}, {matched['clock']} o'clock, "
        f"{disp_rng:.1f} miles, {disp_alt} ft, {m_asp}"
    )
    wez = _locked_wez_suffix(plan, after, disp_rng)
    if str(matched["unit_type"]).lower() != tgt.unit_type.lower():
        return (
            f"{cue} {m_head} (radar grabbed {matched['unit_type']} "
            f"instead of {tgt.unit_type}).{arm_txt}{wez}"
        )
    return f"{cue} {m_head}.{arm_txt}{wez}"


def _format_targeting_outcome(
    action: str,
    plan: RadarEngagementPlan,
    after: RadarState,
    notes: list[str],
    all_air_contacts: tuple[dict[str, Any], ...] = (),
) -> str:
    if not plan.has_solution or plan.target is None:
        return plan.no_solution_reason or plan.summary or "No solution — no airborne hostiles."
    tgt = plan.target
    asp = tgt.aspect.lower() if tgt.aspect else "unknown aspect"
    head = f"{tgt.unit_type}, {tgt.clock} o'clock, {tgt.range_nm:.1f} miles, {tgt.alt_ft} ft, {asp}"
    arm_txt = " Master Arm hot." if "Master Arm hot" in notes else ""
    if after.locked:
        return _format_locked_outcome(
            plan, tgt, after, arm_txt, head, all_air_contacts=all_air_contacts
        )
    if action == "cycle":
        return f"Stepped target to {head}.{arm_txt}"
    if plan.desired_mode == "TWS" and (
        plan.desired_weapon_class == "fox3" or plan.intent == "all_tws"
    ):
        cnt = max(after.track_count, len(plan.cone_targets))
        if plan.desired_weapon_class != "fox3":
            return (
                f"Tracking {cnt} bandits in TWS — Sparrows onboard need hard lock "
                f"inside 20 miles.{arm_txt}"
            )
        return f"Tracking {cnt} bandits in TWS, primary {head}.{arm_txt}"
    return f"Searching {head} — no lock yet.{arm_txt}"


def _is_airborne_status(st: dict[str, str]) -> bool:
    agl_raw = st.get("flight.altitude_agl_m", "")
    try:
        if agl_raw and float(agl_raw) < 10.0:
            return float(st.get("flight.ias_mps", "99") or "99") >= 45.0
    except ValueError:
        return True
    return True


def _wait_settled_radar_state(
    profile: Path,
    is_live: bool,
    action: str,
    stop: threading.Event,
    *,
    want_stt: bool = False,
) -> RadarState:
    after = world_state.read_live_radar_state(profile)
    if is_live and action == "acquire" and (not after.locked or (want_stt and after.go_stt)):
        for _ in range(3):
            stop.wait(0.25)
            after = world_state.read_live_radar_state(profile)
            if after.locked and (not want_stt or not after.go_stt):
                break
    return after


def execute_radar_targeting(  # noqa: PLR0913 - public cross-module targeting API
    settings: ChatSettings,
    *,
    action: Literal["acquire", "cycle", "drop"],
    intent: RadarIntent = "gaze",
    mode: str = "auto",
    prefer_gaze: bool = True,
    stop: threading.Event,
) -> str:
    """Chuck's Guide state-aware per-module auto-radar targeting executor."""
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    dcs_dir = settings.dcs_dir.strip()
    if "dcs" not in settings.enabled_sims or not dcs_dir:
        raise InvalidInputError("No live DCS session configured for radar targeting.")
    profile = Path(dcs_dir)
    st = dcs_runtime.fresh_bridge_status(profile, 5.0)
    if not st or not st.get("aircraft") or not st.get("session"):
        return "No live DCS aircraft session detected."
    aircraft, session = st["aircraft"].strip(), st["session"].strip()
    if capabilities_for_aircraft(aircraft).aa_radar == "none":
        return f"{aircraft} has no air-to-air radar; use optical gunsight or visual callouts."
    cprof = combat_profile_for(aircraft)
    if action == "drop":
        return _drop_radar_lock(
            settings, aircraft=aircraft, session=session, cprof=cprof, stop=stop
        )
    spec = radar_spec_for_aircraft(aircraft)
    before = world_state.read_live_radar_state(profile, st)
    stores = st.get("flight.payload.stores", "").strip().lower() or _read_live_stores(profile)
    targets = _collect_radar_targets(profile, st, spec, prefer_gaze=prefer_gaze)
    has_f3, has_f1, has_ir = _stores_capabilities(cprof, stores)
    with _power_lock:
        last_name = _last_radar_target.get((aircraft, session), "")
    eff_intent: RadarIntent = "cycle" if action == "cycle" else intent
    plan = solve_radar_engagement(
        targets,
        before,
        intent=eff_intent,
        has_fox3=has_f3,
        has_fox1=has_f1,
        has_ir=has_ir,
        has_hmd=spec.has_hmd or _aircraft_has_hmd(aircraft, cprof),
        last_target_name=last_name,
        spec=spec,
    )
    m_up = mode.strip().upper()
    if m_up in ("TWS", "STT", "P-STT", "PD-STT", "ACM", "HACQ", "RWS") and plan.target is not None:
        plan = plan.model_copy(update={"desired_mode": m_up})
    if not plan.has_solution or plan.target is None:
        return plan.no_solution_reason or plan.summary
    if cprof is None:
        return f"{plan.summary} (No automated radar profile for {aircraft}; use search_commands.)"
    is_live = dcs_runtime.fresh_bridge_status(profile, 3.0) is not None
    rc = _RadarExecCtx(
        settings=settings,
        profile=profile,
        aircraft=aircraft,
        session=session,
        cprof=cprof,
        spec=spec,
        before=before,
        plan=plan,
        stores=stores,
        stop=stop,
        is_live=is_live,
        airborne=_is_airborne_status(st),
    )
    notes = _prepare_radar_state_delta(rc)
    notes.extend(
        _cycle_with_plan(rc, prefer_gaze=prefer_gaze)
        if action == "cycle"
        else _acquire_with_plan(rc)
    )
    after = _wait_settled_radar_state(
        profile,
        is_live,
        action,
        stop,
        want_stt=(plan.desired_weapon_class == "fox1" and plan.intent != "all_tws"),
    )
    with _power_lock:
        if len(_last_radar_target) >= 64:
            _last_radar_target.clear()
        _last_radar_target[(aircraft, session)] = plan.target.name
    fresh_st = dcs_runtime.fresh_bridge_status(profile, 5.0) or st
    all_air = _collect_all_air_contacts(profile, fresh_st)
    return _format_targeting_outcome(action, plan, after, notes, all_air)


def handle_radar_tool(
    settings: ChatSettings,
    name: str,
    arguments: dict[str, Any],
    stop: threading.Event,
) -> str:
    """Dispatch LLM acquire_target / cycle_target / drop_lock tool calls."""
    if name == "drop_lock":
        return execute_radar_targeting(settings, action="drop", stop=stop)
    if name == "cycle_target":
        pg = arguments.get("prefer_gaze", True)
        prefer_gaze = pg if isinstance(pg, bool) else True
        return execute_radar_targeting(settings, action="cycle", prefer_gaze=prefer_gaze, stop=stop)
    raw_intent = str(arguments.get("intent", "gaze") or "gaze").strip().lower()
    eff_intent: RadarIntent = (
        raw_intent if raw_intent in ("gaze", "nearest", "all_tws") else "gaze"  # type: ignore[assignment]
    )
    mode = str(arguments.get("mode", "auto") or "auto").strip()
    return execute_radar_targeting(
        settings, action="acquire", intent=eff_intent, mode=mode, stop=stop
    )
