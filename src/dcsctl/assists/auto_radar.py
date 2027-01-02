# SPDX-License-Identifier: GPL-3.0-or-later
"""State-aware Chuck's Guide Auto-Radar targeting and closed-loop acquisition assist."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dcsctl.adapters import dcs_runtime, world_state
from dcsctl.assists import combat_profiles
from dcsctl.assists.combat_profiles import AircraftCombatProfile
from dcsctl.core.aircraft_modules import capabilities_for_aircraft
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.guided_coach import CoachSession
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
from dcsctl.core.solvers import RadarGridState, step_radar_grid_search
from dcsctl.core.tactical import compute_aspect, compute_bra, is_ground_threat

_HMS_PREFIXES = ("Su-27", "Su-33", "MiG-29", "J-11")
_WEAPON_CLASS_TOKENS: dict[str, tuple[str, ...]] = {
    "fox3": ("120", "amraam", "54", "phoenix", "77"),
    "fox1": ("aim-7", "aim_7", "sparrow", "r-27"),
    "ir": ("aim-9", "aim_9", "sidewinder", "r-73", "r-60"),
}
_MASTER_ARM_BIND_QUERIES: dict[str, str] = {
    "FA-18C_hornet": "Master Arm Switch - ARM",
    "F-16C_50": "MASTER ARM Switch - MASTER ARM",
    "F-14B": "Master arm on and cover open",
}
_ACM_MODE_LABELS = frozenset({"ACM", "HACQ", "WACQ", "VACQ", "BST", "PAL", "VSL"})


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
        combat_profiles._run_profile_seq(settings, coach, seq, stop, is_live=is_live)
        lbl = (
            "Vertical VACQ Lock"
            if seq == cprof.acm_vert_seq
            else ("Wide WACQ 10 NM Lock" if seq == cprof.acm_wide_seq else "Helmet HACQ")
        )
        return lbl, False
    combat_profiles._ensure_bvr_scope(settings, coach, cprof, stop)
    if step_idx > 0 or elev_p != 0:
        combat_profiles._apply_solver_elev(settings, coach, cprof, elev_p, stop)
    use_tws = (
        step_idx == 0 and mode == "TWS" and has_tws_ff and rng > 10.5 and bool(cprof.tws_lock_seq)
    )
    seq = cprof.tws_lock_seq if use_tws else (cprof.stt_lock_seq or cprof.tws_lock_seq)
    if step_idx >= 2 and rng <= 10.5 and cprof.acm_wide_seq:
        seq = cprof.acm_wide_seq
        lbl = "Wide WACQ 10 NM Lock"
    else:
        lbl = "TWS AUTO Multi-Track (L&S + DT2)" if use_tws else "BVR AACQ Lock"
    combat_profiles._run_profile_seq(settings, coach, seq, stop, is_live=is_live, final_wait=0.55)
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
            combat_profiles._run_profile_seq(
                settings, coach, cprof.stt_lock_seq, stop, is_live=is_live
            )
            return "TWS L&S Stepped -> STT"
        return "TWS L&S Stepped"
    if coach.procedure_id in ("aa_lock", "bfm_dogfight") and cprof.unlock_query:
        # Pilot explicitly requested a fresh lock while locked on a stale/friendly/wrong track:
        # break the old lock first so we actively re-acquire the bandit in front of the nose!
        combat_profiles._execute_profile_query(
            settings, coach.aircraft, coach.session, cprof.unlock_query, stop
        )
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
    """Run closed-loop step_radar_grid_search driven by the AircraftCombatProfile."""
    has_aa_radar = capabilities_for_aircraft(coach.aircraft).aa_radar != "none"
    is_live = dcs_runtime.fresh_bridge_status(profile, 3.0) is not None
    can_observe_lock = bool(coach.session and cprof.lock_bios_fields)
    init_act = initial_plan.get("active") if initial_plan else None
    init_rng = float(str(init_act.get("range_nm", 0.0))) if isinstance(init_act, dict) else 0.0
    max_iters = 4 if (is_live and can_observe_lock and init_rng <= 45.0) else 1
    has_tws_ff = combat_profiles._profile_has_tws_fire_and_forget(
        cprof, combat_profiles._read_live_stores(profile)
    )
    grid = RadarGridState(target_index=target_index)
    last_plan = initial_plan
    final_label = ""
    for step_idx in range(max_iters):
        if stop.is_set():
            break
        plan = (
            (combat_profiles._read_dcs_radar_plan(profile, target_index) or last_plan)
            if (is_live and step_idx > 0)
            else (last_plan or combat_profiles._read_dcs_radar_plan(profile, target_index))
        )
        if plan is not None:
            last_plan = plan
        act_d = last_plan.get("active") if last_plan else None
        rng = float(str(act_d.get("range_nm", 99.0))) if isinstance(act_d, dict) else 99.0
        if step_idx == 0 and combat_profiles.read_aircraft_lock_state(
            profile, coach.aircraft, coach.session
        ):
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
            ok_sw = combat_profiles._run_profile_seq(
                settings, coach, cprof.stt_lock_seq, stop, is_live=is_live
            )
            final_label = "Radar Search Sweep" if ok_sw else "No airborne hostiles detected."
            break
        if act_kind == "turn_to_gimbal":
            if cprof.acm_helmet_seq and rng <= 15.0:
                combat_profiles._run_profile_seq(
                    settings, coach, cprof.acm_helmet_seq, stop, is_live=is_live
                )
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
            can_observe_lock
            and combat_profiles.read_aircraft_lock_state(profile, coach.aircraft, coach.session)
        ):
            break
    return final_label or "Radar Acquisition", _format_active_diagnosis(last_plan, grid)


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
    pres = combat_profiles._slot_presence(cprof, stores)
    has_f3 = any(
        not s.is_ir and not s.needs_stt and h for s, h in zip(cprof.weapons, pres, strict=True)
    )
    has_f1 = any(
        not s.is_ir and s.needs_stt and h for s, h in zip(cprof.weapons, pres, strict=True)
    )
    has_ir = any(s.is_ir and h for s, h in zip(cprof.weapons, pres, strict=True))
    return has_f3, has_f1, has_ir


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
    pinned = (
        world_state.get_world_engine().consume_pinned_hostile_gaze(
            status.get("session", ""), status.get("aircraft", "")
        )
        if prefer_gaze
        else ()
    )
    gaze_air = list(pinned or world_state._parse_dcs_hostile_gaze(status)) if prefer_gaze else []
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
        if combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, query, rc.stop
        ):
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
        if st.range_scale_nm != preset_nm and combat_profiles._execute_profile_query(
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
        if chk.range_scale_nm == 10 and combat_profiles._execute_profile_query(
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
        with combat_profiles._power_lock:
            est_cur = combat_profiles._radar_est_elev_deg.get(sess_key, 0.0)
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
    combat_profiles._apply_solver_elev(rc.settings, coach_stub, rc.cprof, pulses, rc.stop)
    if rc.plan.elev_relative_unknown:
        with combat_profiles._power_lock:
            if len(combat_profiles._radar_est_elev_deg) >= 64:
                combat_profiles._radar_est_elev_deg.clear()
            combat_profiles._radar_est_elev_deg[sess_key] = max(
                -55.0, min(55.0, est_cur + pulses * 6.0)
            )
    return f"Elev {eff_delta:+.1f} deg"


def _apply_az_zone_delta(rc: _RadarExecCtx) -> str:
    if rc.plan.desired_az_zone not in ("LEFT", "RIGHT"):
        return ""
    q = "Scan Zone Left" if rc.plan.desired_az_zone == "LEFT" else "Scan Zone Right"
    if combat_profiles._execute_profile_query(rc.settings, rc.aircraft, rc.session, q, rc.stop):
        return f"Az {rc.plan.desired_az_zone}"
    return ""


def _refresh_live_radar(rc: _RadarExecCtx, cur: RadarState) -> RadarState:
    if not rc.is_live:
        return cur
    rc.stop.wait(0.28)
    refreshed = world_state.read_live_radar_state(rc.profile)
    return refreshed if refreshed.source else cur


def _maybe_auto_arm_master(rc: _RadarExecCtx) -> str:
    if not rc.airborne or rc.before.master_arm != "SAFE":
        return ""
    bind_q = _MASTER_ARM_BIND_QUERIES.get(rc.cprof.aircraft_family, "Master Arm Switch - ARM")
    if combat_profiles._execute_profile_query(
        rc.settings, rc.aircraft, rc.session, bind_q, rc.stop
    ):
        return "Master Arm hot"
    bf = "MASTER_ARM_SW" if rc.cprof.aircraft_family in ("FA-18C_hornet", "F-16C_50") else ""
    bv = 2 if rc.cprof.aircraft_family == "F-16C_50" else 1
    if bf and combat_profiles._execute_bios_or_query(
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


def _maybe_exit_acm_for_bvr(rc: _RadarExecCtx, cur: RadarState) -> tuple[str, RadarState]:
    if rc.plan.desired_mode in ("HACQ", "ACM") or not rc.cprof.unlock_query or cur.locked:
        return "", cur
    sess_key = (rc.aircraft, rc.session)
    with combat_profiles._power_lock:
        tracked_acm = sess_key in combat_profiles._radar_in_acm
    if not tracked_acm and cur.mode.upper() not in _ACM_MODE_LABELS:
        return "", cur
    if combat_profiles._execute_profile_query(
        rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
    ):
        with combat_profiles._power_lock:
            combat_profiles._radar_in_acm.discard(sess_key)
            combat_profiles._radar_est_elev_deg.pop(sess_key, None)
        return "Exit ACM", _refresh_live_radar(rc, cur)
    return "", cur


def _maybe_enter_tws(rc: _RadarExecCtx, cur: RadarState) -> tuple[str, RadarState]:
    if (
        rc.plan.desired_mode == "TWS"
        and not cur.mode.upper().startswith("TWS")
        and rc.cprof.tws_mode_query
        and (not rc.cprof.tws_requires_radar_page or cur.radar_page_visible is True)
        and combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.tws_mode_query, rc.stop
        )
    ):
        cur = _refresh_live_radar(rc, cur)
        if rc.cprof.aircraft_family == "FA-18C_hornet":
            combat_profiles._execute_profile_query(
                rc.settings, rc.aircraft, rc.session, "Right MDI PB 13", rc.stop
            )
            cur = _refresh_live_radar(rc, cur)
        elif rc.cprof.aircraft_family == "F-16C_50":
            for _ in range(3):
                if cur.mode.upper().startswith("TWS"):
                    break
                if not combat_profiles._execute_profile_query(
                    rc.settings, rc.aircraft, rc.session, rc.cprof.tws_mode_query, rc.stop
                ):
                    break
                cur = _refresh_live_radar(rc, cur)
        return "TWS", cur
    return "", cur


def _maybe_select_weapon(rc: _RadarExecCtx, cur: RadarState) -> tuple[str, RadarState]:
    if rc.plan.target is None or _weapon_matches_class(
        cur.active_weapon, rc.plan.desired_weapon_class
    ):
        return "", cur
    wpn_name, wpn_q = combat_profiles.select_best_weapon(
        rc.cprof, rc.stores, rc.plan.target.range_nm
    )
    if wpn_q and combat_profiles._execute_profile_query(
        rc.settings, rc.aircraft, rc.session, wpn_q, rc.stop
    ):
        with combat_profiles._power_lock:
            combat_profiles._radar_est_elev_deg.pop((rc.aircraft, rc.session), None)
        return wpn_name or wpn_q, _refresh_live_radar(rc, cur)
    return "", cur


def _prepare_radar_state_delta(rc: _RadarExecCtx) -> list[str]:
    notes: list[str] = []
    cur = rc.before
    fc3_family = rc.cprof.aircraft_family in ("F-15C", "Su-27", "F-5E-3_FC")
    need_aa_mode = (
        (rc.plan.desired_mode not in ("HACQ", "ACM") or rc.cprof.aircraft_family == "F-5E-3_FC")
        and rc.cprof.aa_mode_query
        and (
            (cur.master_mode and cur.master_mode != "A/A")
            or (not cur.master_mode and (fc3_family or rc.cprof.aircraft_family == "F-16C_50"))
        )
    )
    if need_aa_mode and combat_profiles._execute_profile_query(
        rc.settings, rc.aircraft, rc.session, rc.cprof.aa_mode_query, rc.stop
    ):
        notes.append("Mode A/A")
        cur = _refresh_live_radar(rc, cur)
    if cur.power in ("off", "stby") and (rc.cprof.power_opr_query or rc.cprof.power_opr_bios[0]):
        bf, bv = rc.cprof.power_opr_bios
        if combat_profiles._execute_bios_or_query(
            rc.settings,
            rc.aircraft,
            rc.session,
            rc.cprof.power_opr_query,
            rc.stop,
            bios_field=bf,
            bios_value=bv if bf else None,
        ):
            notes.append("Radar OPR")
            if rc.is_live:
                rc.stop.wait(0.65 if fc3_family else 0.35)
            cur = _refresh_live_radar(rc, cur)
    if arm_note := _maybe_auto_arm_master(rc):
        notes.append(arm_note)
    if (
        rc.plan.desired_mode == "HACQ"
        and cur.hmd_on is False
        and rc.cprof.hmd_bios_field
        and combat_profiles._execute_bios_or_query(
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
    for step_fn in (_maybe_exit_acm_for_bvr, _maybe_select_weapon, _maybe_enter_tws):
        step_note, cur = step_fn(rc, cur)
        if step_note:
            notes.append(step_note)
    if rc.plan.desired_mode not in ("HACQ", "ACM"):
        if rng_note := _apply_range_delta(rc, cur):
            notes.append(rng_note)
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
    elif (rc.plan.desired_mode == "HACQ" or sub in ("HACQ", "HMS", "BORE")) and (
        rc.plan.target is None
        or rc.plan.target.from_gaze
        or abs(rc.plan.target.rel_deg) > 8.0
        or sub == "BORE"
    ):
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
        dead_ahead_ru = (
            cp.aircraft_family == "Su-27"
            and rc.plan.target is not None
            and not rc.plan.target.from_gaze
            and abs(rc.plan.target.rel_deg) <= 8.0
        )
        if dead_ahead_ru:
            res = ((cp.acm_vert_seq, "Vertical ACM"), (cp.acm_wide_seq, "Wide ACM"))
        elif allow_vert:
            res = (
                (cp.acm_vert_seq, sub or "Vertical ACM"),
                (cp.acm_wide_seq, "Wide ACM"),
                (cp.acm_helmet_seq, "Helmet ACM"),
            )
        else:
            res = ((cp.acm_wide_seq, "Wide ACM"), (cp.acm_helmet_seq, "Helmet ACM"))
    return res


def _acquire_wvr_with_plan(rc: _RadarExecCtx, coach_stub: CoachSession) -> list[str]:
    if rc.before.locked and not rc.plan.already_on_target and rc.cprof.unlock_query:
        combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
        )
        if rc.is_live:
            rc.stop.wait(0.2)
    sess_key = (rc.aircraft, rc.session)
    with combat_profiles._power_lock:
        if len(combat_profiles._radar_in_acm) >= 64:
            combat_profiles._radar_in_acm.clear()
        combat_profiles._radar_in_acm.add(sess_key)
    tried: list[str] = []
    locked_now = False
    for seq, lbl in _wvr_submode_sequences(rc):
        if not seq or lbl in tried:
            continue
        wait_s = (
            2.6
            if rc.cprof.aircraft_family == "F-14B"
            else (1.7 if rc.cprof.aircraft_family in ("Su-27", "F-5E-3_FC") else 0.95)
        )
        combat_profiles._run_profile_seq(
            rc.settings, coach_stub, seq, rc.stop, is_live=rc.is_live, final_wait=wait_s
        )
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
        combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
        )
        with combat_profiles._power_lock:
            combat_profiles._radar_in_acm.discard(sess_key)
            combat_profiles._radar_est_elev_deg.pop(sess_key, None)
        rc.stop.wait(0.28)
        combat_profiles._run_profile_seq(
            rc.settings, coach_stub, rc.cprof.stt_lock_seq, rc.stop, is_live=True, final_wait=0.6
        )
        tried.append("AACQ Fallback")
    return tried


def _fc3_bvr_tdc_sweep(rc: _RadarExecCtx, coach_stub: CoachSession) -> list[str]:
    if not rc.is_live or rc.cprof.aircraft_family not in ("F-15C", "Su-27", "F-5E-3_FC"):
        return []
    if world_state.read_live_radar_state(rc.profile).locked or rc.plan.target is None:
        return []
    notes: list[str] = []
    if rc.plan.target.range_nm >= 28.0 and rc.cprof.range_inc_query:
        combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.range_inc_query, rc.stop
        )
        rc.stop.wait(0.35)
        notes.append("Range Zoom Out")
    slew_dirs = (
        ("Target Designator Up", "Target Designator Up", "Target Designator Up")
        if rc.plan.target.range_nm >= 22.0
        else ("Target Designator Down", "Target Designator Up", "Target Designator Up")
    )
    for slew_q in slew_dirs:
        if rc.stop.is_set():
            break
        if not combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, slew_q, rc.stop
        ):
            break
        rc.stop.wait(0.45)
        combat_profiles._run_profile_seq(
            rc.settings, coach_stub, ("Target Lock",), rc.stop, is_live=True, final_wait=0.45
        )
        if world_state.read_live_radar_state(rc.profile).locked:
            notes.append("TDC Lock")
            break
    return notes


def _run_tws_acquire_seq(rc: _RadarExecCtx, coach_stub: CoachSession, seq: tuple[str, ...]) -> None:
    if rc.is_live and rc.cprof.aircraft_family == "F-16C_50":
        rc.stop.wait(1.8)
    combat_profiles._run_profile_seq(
        rc.settings, coach_stub, seq, rc.stop, is_live=rc.is_live, final_wait=0.5
    )


def _acquire_with_plan(rc: _RadarExecCtx) -> list[str]:
    if rc.plan.target is None or not rc.plan.has_solution:
        return []
    needs_stt_upgrade = (
        rc.before.go_stt and rc.plan.desired_weapon_class == "fox1" and rc.plan.intent != "all_tws"
    ) or (rc.plan.desired_mode == "STT" and rc.before.mode.upper().startswith("TWS"))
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
        combat_profiles._run_profile_seq(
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
            _run_tws_acquire_seq(rc, coach_stub, seq)
            lbl = "STT Lock" if needs_hard_lock else "TWS Multi-Track"
            tws_notes = [lbl, *_fc3_bvr_tdc_sweep(rc, coach_stub)]
        else:
            tws_notes = [
                "TWS Multi-Track" if rc.cprof.aircraft_family == "FA-18C_hornet" else "TWS Active"
            ]
        return tws_notes
    if rc.plan.desired_mode in ("HACQ", "ACM"):
        return _acquire_wvr_with_plan(rc, coach_stub)
    if rc.before.locked and not rc.plan.already_on_target and rc.cprof.unlock_query:
        combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
        )
        if rc.is_live:
            rc.stop.wait(0.25)
    seq = (
        ("jester:stt_enemy_ahead", "jester:toggle_pd_pstt")
        if (rc.plan.desired_mode == "P-STT" and rc.cprof.aircraft_family == "F-14B")
        else (rc.cprof.stt_lock_seq or rc.cprof.tws_lock_seq)
    )
    notes: list[str] = []
    if seq:
        combat_profiles._run_profile_seq(
            rc.settings, coach_stub, seq, rc.stop, is_live=rc.is_live, final_wait=0.5
        )
        notes.append(f"Acquire {rc.plan.desired_mode}")
        if rc.is_live and rc.cprof.aircraft_family == "F-14B":
            rc.stop.wait(2.5)
            cur_f14 = world_state.read_live_radar_state(rc.profile)
            if not cur_f14.locked:
                fb_q = "jester:radar_track_1" if cur_f14.track_count > 0 else "jester:stt_ahead"
                combat_profiles._execute_profile_query(
                    rc.settings, rc.aircraft, rc.session, fb_q, rc.stop
                )
                rc.stop.wait(2.5)
                notes.append("Jester Track #1" if cur_f14.track_count > 0 else "Jester STT Ahead")
        notes.extend(_fc3_bvr_tdc_sweep(rc, coach_stub))
    return notes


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
            combat_profiles._execute_profile_query(
                rc.settings, rc.aircraft, rc.session, rc.cprof.unlock_query, rc.stop
            )
            if rc.is_live:
                rc.stop.wait(0.2)
        combat_profiles._run_profile_seq(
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
        if combat_profiles._execute_profile_query(rc.settings, rc.aircraft, rc.session, q, rc.stop):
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
        if not combat_profiles._execute_profile_query(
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
    if is_live and cprof is not None and cprof.aircraft_family == "FA-18C_hornet":
        if (
            before.mode.upper().startswith("TWS")
            and before.radar_page_visible is True
            and cprof.tws_mode_query
        ):
            combat_profiles._execute_profile_query(
                settings, aircraft, session, cprof.tws_mode_query, stop
            )
            stop.wait(0.28)
        if before.radar_page_visible is True:
            combat_profiles._execute_profile_query(
                settings, aircraft, session, "Right MDI PB 14", stop
            )
            stop.wait(0.35)
            after_reset = world_state.read_live_radar_state(profile)
            if not after_reset.locked:
                with combat_profiles._power_lock:
                    combat_profiles._last_radar_target.pop((aircraft, session), None)
                    combat_profiles._radar_est_elev_deg.pop((aircraft, session), None)
                    combat_profiles._radar_in_acm.discard((aircraft, session))
                mode_txt = f" ({after_reset.mode})" if after_reset.mode else ""
                return f"Lock dropped{mode_txt}."
    elif (
        cprof is not None
        and cprof.aircraft_family == "FA-18C_hornet"
        and before.mode.upper().startswith("TWS")
        and before.radar_page_visible is True
        and cprof.tws_mode_query
    ):
        combat_profiles._execute_profile_query(
            settings, aircraft, session, cprof.tws_mode_query, stop
        )
    queries = (
        (cprof.unlock_query,)
        if (cprof is not None and cprof.unlock_query)
        else ("Undesignate", "Return To Search", "Break Lock")
    )
    sent = next(
        (
            q
            for q in queries
            if q and combat_profiles._execute_profile_query(settings, aircraft, session, q, stop)
        ),
        "",
    )
    if is_live and cprof is not None and cprof.aircraft_family == "F-16C_50":
        stop.wait(0.25)
        if world_state.read_live_radar_state(profile).locked and cprof.unlock_query:
            combat_profiles._execute_profile_query(
                settings, aircraft, session, cprof.unlock_query, stop
            )
        if before.mode.upper() in (_ACM_MODE_LABELS | {"NO_RAD", "20", "60", "BORE", "SLEW"}):
            combat_profiles._execute_profile_query(
                settings, aircraft, session, "DOGFIGHT/Missile Override Switch - CENTER", stop
            )
    with combat_profiles._power_lock:
        combat_profiles._last_radar_target.pop((aircraft, session), None)
        combat_profiles._radar_est_elev_deg.pop((aircraft, session), None)
        combat_profiles._radar_in_acm.discard((aircraft, session))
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
    if after.locked_friendly:
        rng_s = (
            f"{after.locked_range_nm:.1f} miles"
            if after.locked_range_nm is not None
            else "unknown range"
        )
        return (
            f"WARNING — radar IFF shows FRIENDLY locked at {rng_s}! "
            f"Say 'switch target' or 'drop lock' to undesignate.{arm_txt}"
        )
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
        if plan.desired_weapon_class != "fox3":
            msg = (
                f"Tracking {after.track_count} tracks in TWS — Sparrows onboard need hard lock "
                f"inside 20 miles.{arm_txt}"
                if after.track_count > 0
                else f"TWS searching for {head} — Sparrows need hard lock inside 20 miles.{arm_txt}"
            )
        else:
            msg = (
                f"Tracking {after.track_count} tracks in TWS, primary {head}.{arm_txt}"
                if after.track_count > 0
                else f"TWS searching for {head} — no radar tracks yet.{arm_txt}"
            )
        return msg
    return f"Searching {head} — no lock yet.{arm_txt}"


def _is_airborne_status(st: dict[str, str]) -> bool:
    agl_raw = st.get("flight.altitude_agl_m", "")
    try:
        if agl_raw and float(agl_raw) < 10.0:
            return float(st.get("flight.ias_mps", "99") or "99") >= 45.0
    except ValueError:
        return True
    return True


def _wait_settled_radar_state(  # noqa: PLR0913 - live radar polling helper
    profile: Path,
    is_live: bool,
    action: str,
    stop: threading.Event,
    *,
    want_stt: bool = False,
    aircraft: str = "",
) -> RadarState:
    after = world_state.read_live_radar_state(profile)
    polls = 10 if aircraft.startswith("F-14") else 6
    wait_s = 0.35 if aircraft.startswith("F-14") else 0.25
    if is_live and action == "acquire" and (not after.locked or (want_stt and after.go_stt)):
        for _ in range(polls):
            stop.wait(wait_s)
            after = world_state.read_live_radar_state(profile)
            if after.locked and (not want_stt or not after.go_stt):
                break
    return after


def _is_locked_friendly(after: RadarState, all_air: tuple[dict[str, Any], ...]) -> bool:
    if after.locked_friendly:
        return True
    matched = _match_locked_contact(after, all_air)
    return bool(matched is not None and matched.get("is_friendly"))


def _step_off_friendly_lock(
    rc: _RadarExecCtx, after: RadarState, all_air: tuple[dict[str, Any], ...]
) -> RadarState:
    if not (rc.is_live and after.locked and _is_locked_friendly(after, all_air)):
        return after
    can_cycle = (
        bool(rc.cprof.cycle_ls_query) and rc.cprof.cycle_ls_query not in rc.cprof.stt_lock_seq
    )
    query = rc.cprof.cycle_ls_query if can_cycle else rc.cprof.unlock_query
    if not query:
        return after
    cur = after
    for _ in range(3 if can_cycle else 1):
        if not combat_profiles._execute_profile_query(
            rc.settings, rc.aircraft, rc.session, query, rc.stop
        ):
            break
        rc.stop.wait(0.45)
        cur = world_state.read_live_radar_state(rc.profile)
        if not cur.locked or not _is_locked_friendly(cur, all_air):
            break
    return cur


def _validate_live_radar_session(
    settings: ChatSettings, stop: threading.Event
) -> tuple[Path, dict[str, str], str, str] | str:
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
    return (profile, st, aircraft, session)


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
    validated = _validate_live_radar_session(settings, stop)
    if isinstance(validated, str):
        return validated
    profile, st, aircraft, session = validated
    cprof = combat_profiles.combat_profile_for(aircraft)
    if action == "drop":
        return _drop_radar_lock(
            settings, aircraft=aircraft, session=session, cprof=cprof, stop=stop
        )
    spec = radar_spec_for_aircraft(aircraft)
    before = world_state.read_live_radar_state(profile, st)
    stores = st.get(
        "flight.payload.stores", ""
    ).strip().lower() or combat_profiles._read_live_stores(profile)
    targets = _collect_radar_targets(profile, st, spec, prefer_gaze=prefer_gaze)
    has_f3, has_f1, has_ir = _stores_capabilities(cprof, stores)
    with combat_profiles._power_lock:
        last_name = combat_profiles._last_radar_target.get((aircraft, session), "")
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
        aircraft=aircraft,
    )
    fresh_st = dcs_runtime.fresh_bridge_status(profile, 5.0) or st
    all_air = _collect_all_air_contacts(profile, fresh_st)
    if action == "acquire":
        after = _step_off_friendly_lock(rc, after, all_air)
    with combat_profiles._power_lock:
        if len(combat_profiles._last_radar_target) >= 64:
            combat_profiles._last_radar_target.clear()
        combat_profiles._last_radar_target[(aircraft, session)] = plan.target.name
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
