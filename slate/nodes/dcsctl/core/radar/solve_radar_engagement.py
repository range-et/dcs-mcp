def solve_radar_engagement(
    targets: tuple[RadarTargetSpec, ...],
    radar_state: RadarState,
    *,
    intent: RadarIntent = "nearest",
    has_fox3: bool = True,
    has_fox1: bool = False,
    has_ir: bool = True,
    has_hmd: bool = True,
    last_target_name: str = "",
    spec: RadarHardwareSpec | None = None,
) -> RadarEngagementPlan:
    hw = spec if spec is not None else RadarHardwareSpec()
    scales = hw.range_scales_nm or (10, 20, 40, 80, 160)
    if not targets:
        msg = f'NO SOLUTION ({hw.radar_name}): No airborne hostiles detected.'
        return RadarEngagementPlan(intent=intent, radar_name=hw.radar_name, has_solution=False, no_solution_reason=msg, summary=msg)
    ranked = tuple(sorted(targets, key=lambda t: (-t.threat_score, t.range_nm, abs(t.rel_deg))))
    cone = tuple(t for t in ranked if t.in_gimbal and t.in_radar_range)[:max(1, hw.tws_max_tracks or 10)]
    tgt, already = _pick_engagement_target(ranked, cone, radar_state, intent, last_target_name)
    wpn = 'ir' if (tgt.range_nm <= 6.0 and has_ir) else ('fox3' if (has_fox3 and not hw.wvr_only) else ('fox1' if (has_fox1 and not hw.wvr_only) else ('ir' if has_ir else 'gun')))
    dmode, acm_sub, drng, daz, dbars, dprf, daz_zone = _solve_module_radar_params(tgt, cone, hw, intent, has_fox3, has_fox1, has_hmd)
    rsteps = (scales.index(drng) - scales.index(radar_state.range_scale_nm)) if (radar_state.range_scale_nm in scales and drng in scales) else 0
    if radar_state.elev_deg is not None:
        edelta, eunk = round(tgt.elev_deg - radar_state.elev_deg, 1), False
    elif radar_state.elev_band_ft is not None:
        lo, hi = radar_state.elev_band_ft
        edelta, eunk = (0.0, False) if (lo <= tgt.alt_ft <= hi) else (round(tgt.elev_deg, 1), True)
    else:
        edelta, eunk = round(tgt.elev_deg, 1), True
    has_sol, turn, no_sol = _check_radar_cone_solution(tgt, hw)
    steps = [s for s in ('radar OPR' if radar_state.power in ('off', 'stby') else '', 'Mode A/A' if (radar_state.master_mode and radar_state.master_mode != 'A/A') else '', f'mode {radar_state.mode}->{dmode}' if (radar_state.mode and radar_state.mode != dmode) else '', f'range {radar_state.range_scale_nm}->{drng} NM' if rsteps != 0 else '', f'elev {edelta:+.1f} deg' if abs(edelta) > 2.5 else '', 'NO SOLUTION' if not has_sol else ('already locked' if (already and intent != 'cycle') else f'{intent} {acm_sub or dmode}')) if s]
    mlbl = f'{dmode}/{acm_sub}' if acm_sub and acm_sub != dmode else dmode
    summary = no_sol if not has_sol else f'{hw.radar_name} SOLUTION: {tgt.unit_type} ({tgt.clock} o\'clock, {tgt.range_nm:.1f} NM, {tgt.alt_ft} ft, {tgt.aspect or "UNK"} {tgt.speed_kt} kt) -> {mlbl} {drng} NM {daz} deg/{dbars}B' + (f' {dprf}' if dprf else '') + (f' [{daz_zone}]' if daz_zone else '') + '.'
    return RadarEngagementPlan(intent=intent, radar_name=hw.radar_name, has_solution=has_sol, no_solution_reason=no_sol, target=tgt, cone_targets=cone, desired_mode=dmode, desired_acm_submode=acm_sub, desired_range_nm=drng, desired_az_deg=daz, desired_bars=dbars, desired_prf=dprf, desired_az_zone=daz_zone, desired_weapon_class=wpn, elev_delta_deg=edelta, elev_relative_unknown=eunk, range_delta_steps=rsteps, already_on_target=already, need_turn=turn, steps_needed=tuple(steps), summary=summary)
