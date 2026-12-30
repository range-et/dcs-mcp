def score_radar_target(
    name: str,
    unit_type: str,
    obj_id: str,
    range_nm: float,
    bearing_deg: int,
    rel_deg: int,
    clock: int,
    alt_ft: int,
    own_alt_ft: float,
    *,
    aspect: str = "",
    speed_kt: int = 0,
    own_spd_kt: float = 350.0,
    max_radar_range_nm: float = 80.0,
    gimbal_deg: float = 60.0,
    from_gaze: bool = False,
    look_deg: float | None = None,
    spec: RadarHardwareSpec | None = None,
) -> RadarTargetSpec:
    alt_d = alt_ft - round(own_alt_ft)
    elev = round(max(-85.0, min(85.0, math.degrees(math.atan2(alt_d * 0.3048, max(500.0, range_nm * 1852.0))))), 1)
    ut = unit_type.lower()
    cls_pts = -25.0 if any(t in ut for t in _SUPPORT_TOKENS) else (
        45.0 if any(t in ut for t in _FIGHTER_TOKENS) else (
            30.0 if any(t in ut for t in _STRIKER_TOKENS) else (
                20.0 if any(t in ut for t in _HELI_TOKENS) else 15.0)))
    asp = aspect.upper().strip()
    asp_pts, c_mul = {'HOT': (25.0, 1.0), 'FLANK': (15.0, 0.5), 'BEAM': (5.0, 0.0), 'DRAGGING': (-10.0, -1.0)}.get(asp, (0.0, 0.0))
    closing = round(own_spd_kt + c_mul * speed_kt)
    az_lim = spec.gimbal_az_deg if spec is not None else gimbal_deg
    el_up = spec.gimbal_el_up_deg if spec is not None else gimbal_deg
    el_dn = spec.gimbal_el_down_deg if spec is not None else gimbal_deg
    rng_lim = (spec.max_rear_nm if asp == 'DRAGGING' else spec.max_bvr_nm) if spec is not None else max_radar_range_nm
    in_az = abs(rel_deg) <= az_lim
    in_el = -el_dn <= elev <= el_up
    in_gmb = in_az and in_el
    in_rng = range_nm <= rng_lim
    g_score = (
        round(1.0 / ((1.0 + max(0.0, look_deg) / 3.0) * (1.0 + max(0.0, range_nm) / 15.0)), 4)
        if (from_gaze and look_deg is not None)
        else (round(1.0 / (1.0 + max(0.0, range_nm) / 15.0), 4) if from_gaze else 0.0)
    )
    score = cls_pts + asp_pts + max(-10.0, min(15.0, closing / 40.0)) + max(0.0, 60.0 - range_nm * 0.75) - abs(rel_deg) * 0.35 - (0.0 if in_rng else 80.0) - (0.0 if in_gmb else 25.0) + (200.0 if from_gaze else 0.0)
    return RadarTargetSpec(
        name=name, unit_type=unit_type, obj_id=obj_id, range_nm=round(range_nm, 1),
        bearing_deg=bearing_deg % 360, rel_deg=rel_deg, clock=clock, alt_ft=alt_ft,
        alt_delta_ft=alt_d, elev_deg=elev, aspect=asp, speed_kt=speed_kt, closing_kt=closing,
        threat_score=round(score, 2), in_az_cone=in_az, in_el_cone=in_el, in_gimbal=in_gmb,
        in_radar_range=in_rng, from_gaze=from_gaze,
        look_deg=round(look_deg, 1) if look_deg is not None else None, gaze_score=g_score)
