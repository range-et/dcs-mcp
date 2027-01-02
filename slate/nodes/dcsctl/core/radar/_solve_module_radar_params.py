def _solve_module_radar_params(
    tgt: RadarTargetSpec,
    cone: tuple[RadarTargetSpec, ...],
    spec: RadarHardwareSpec,
    intent: RadarIntent,
    has_fox3: bool,
    has_fox1: bool,
    has_hmd: bool,
) -> tuple[str, str, int, int, int, str, str]:
    scales = spec.range_scales_nm or (10, 20, 40, 80, 160)
    drng = next((s for s in scales if s >= max(float(scales[0]), tgt.range_nm * 1.25)), scales[-1])
    daz_zone = ('LEFT' if tgt.rel_deg < -20 else ('RIGHT' if tgt.rel_deg > 20 else 'CENTER')) if spec.discrete_az_zones else ''
    if spec.has_pulse_notch_mode and tgt.aspect == 'BEAM' and tgt.range_nm <= spec.pulse_stt_max_nm:
        dprf = 'PULSE'
    elif tgt.aspect == 'HOT':
        dprf = 'HI'
    elif tgt.aspect == 'DRAGGING':
        dprf = 'MED'
    else:
        dprf = 'HI' if spec.requires_single_prf_for_tws else 'ILV'
    acm_sub = ''
    if spec.wvr_only:
        dmode = 'ACM' if tgt.range_nm <= spec.acm_max_range_nm else 'STT'
        acm_sub = 'DG' if tgt.range_nm <= 0.9 else ('DM' if tgt.range_nm <= 5.0 else 'MSL')
    elif (intent == 'all_tws' and spec.has_tws) or (intent == 'cycle' and spec.has_tws and tgt.range_nm > spec.acm_max_range_nm and len(cone) >= 2):
        dmode = 'TWS'
    elif spec.has_hmd and has_hmd and tgt.from_gaze and tgt.range_nm <= spec.hacq_range_nm:
        dmode = 'HACQ'
        acm_sub = 'HMS' if spec.discrete_az_zones else 'HACQ'
    elif tgt.range_nm <= spec.acm_max_range_nm:
        dmode = 'ACM'
        if spec.aircraft_family == 'F-14B':
            acm_sub = ('VSL_HI' if tgt.elev_deg >= 15.0 else 'VSL_LO') if tgt.range_nm <= spec.acm_vert_range_nm else 'PAL'
        elif spec.aircraft_family == 'FA-18C_hornet':
            acm_sub = 'VACQ' if (tgt.range_nm <= spec.acm_vert_range_nm and abs(tgt.rel_deg) <= 10 and spec.acm_vert_el_min_deg <= tgt.elev_deg <= spec.acm_vert_el_max_deg) else ('WACQ' if abs(tgt.rel_deg) > 10 else 'BST')
        elif spec.aircraft_family == 'F-16C_50':
            acm_sub = 'VERT' if (tgt.range_nm <= spec.acm_vert_range_nm and abs(tgt.rel_deg) <= 10 and tgt.elev_deg > 10.0) else ('HUD' if (tgt.range_nm <= 10.0 and abs(tgt.rel_deg) <= 15) else 'BORE')
        else:
            acm_sub = 'VS' if (tgt.range_nm <= spec.acm_vert_range_nm and abs(tgt.rel_deg) <= 10) else 'BORE'
    elif spec.has_pulse_notch_mode and dprf == 'PULSE' and not (has_fox3 and len(cone) >= 2):
        dmode = 'P-STT'
    elif spec.has_tws and has_fox3 and len(cone) >= 2:
        dmode = 'TWS'
    else:
        dmode = 'PD-STT' if (spec.aircraft_family == 'F-14B' and has_fox1) else ('STT' if has_fox1 else 'RWS')
    if dmode == 'TWS' and spec.tws_az_bar_pairs:
        span = max((abs(c.rel_deg) for c in cone), default=abs(tgt.rel_deg)) * 2
        daz, dbars = next(((az, br) for az, br in sorted(spec.tws_az_bar_pairs) if az >= span), max(spec.tws_az_bar_pairs))
    else:
        daz, dbars = (int(spec.gimbal_az_deg * 2), 4) if not spec.wvr_only else (90, 2)
    return (dmode, acm_sub, int(drng), int(daz), int(dbars), dprf, daz_zone)
