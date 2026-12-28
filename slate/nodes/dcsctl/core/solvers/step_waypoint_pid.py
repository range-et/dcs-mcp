def step_waypoint_pid(kin: Kinematics3D, target: WaypointTarget, state: PidState, dt_s: float = 0.2) -> tuple[FlightControlCommand, PidState]:
    if not math.isfinite(float(dt_s)):
        return (FlightControlCommand(mode=target.mode, reason='invalid_telemetry'), state)
    dt = max(0.05, min(5.0, float(dt_s)))
    dist_m = math.hypot(target.x_m - kin.x_m, target.z_m - kin.z_m)
    lead_t = min(12.0, dist_m / max(80.0, kin.ias_kt * 0.514444)) if target.mode in ('intercept', 'dogfight') and (target.vx_mps != 0.0 or target.vz_mps != 0.0) else 0.0
    des_hdg = (math.degrees(math.atan2(target.z_m + target.vz_mps * lead_t - kin.z_m, target.x_m + target.vx_mps * lead_t - kin.x_m)) + 360.0) % 360.0 if dist_m > 1.0 else (kin.heading_deg % 360.0)
    hdg_err = ((des_hdg - kin.heading_deg + 540.0) % 360.0) - 180.0
    alt_err = target.altitude_ft - kin.altitude_msl_ft
    hdg_i = max(-10.0, min(10.0, (0.0 if state.dodge_active else state.heading_i) + hdg_err * dt * 0.02))
    alt_i = max(-400.0, min(400.0, (0.0 if state.dodge_active else state.alt_i) + alt_err * dt * 0.015))
    stall_guard = kin.airborne and (kin.aoa_deg > STALL_AOA_LIMIT_DEG or kin.ias_kt < STALL_IAS_FLOOR_KT)
    gcas_guard = kin.airborne and kin.altitude_agl_ft is not None and kin.altitude_agl_ft < GCAS_AGL_FLOOR_FT and target.mode != 'approach'
    max_bank = min(float(target.max_bank_deg), 22.0 if (kin.airborne and kin.ias_kt < STALL_IAS_FLOOR_KT + 25.0) else (35.0 if target.mode in ('navigate', 'approach') else 55.0))
    des_bank = 0.0 if gcas_guard else max(-max_bank, min(max_bank, hdg_err * 1.1 + hdg_i * 0.12))
    bank_err = ((des_bank - kin.bank_deg + 180.0) % 360.0) - 180.0
    bank_rate = ((((kin.bank_deg - state.prev_bank_deg + 180.0) % 360.0) - 180.0) / dt) if state.has_prev else 0.0
    pitch_rate = ((kin.pitch_deg - state.prev_pitch_deg) / dt) if state.has_prev else 0.0
    dt_eff = max(0.35, dt)
    max_roll = min(0.25, 0.11 / dt_eff)
    roll_cmd = max(-max_roll, min(max_roll, bank_err * (0.0024 / dt_eff) - bank_rate * 0.0018))
    turn_lift = min(3.0, (abs(kin.bank_deg) / 45.0) * 2.2) if abs(kin.bank_deg) <= 60.0 else 0.0
    des_pitch = max(-10.0, min(12.0, alt_err * 0.005 + alt_i * 0.0015 - kin.vertical_speed_fpm * 0.0018 + turn_lift))
    if gcas_guard:
        des_pitch = max(des_pitch, 8.0)
    elif stall_guard:
        des_pitch = min(des_pitch, 1.5)
    pitch_err = des_pitch - kin.pitch_deg
    max_pitch = 0.32 if abs(pitch_err) > 18.0 else min(0.22, 0.12 / dt_eff)
    pitch_cmd = 0.0 if abs(kin.bank_deg) > 65.0 else max(-max_pitch, min(max_pitch, pitch_err * min(0.015, 0.007 / dt_eff) - pitch_rate * 0.003))
    spd_err = target.target_ias_kt - kin.ias_kt
    thr_cmd = 1.0 if (stall_guard or gcas_guard) else max(0.0, min(1.0, 0.62 + spd_err * 0.012))
    airbrake = (spd_err < -35.0) and not stall_guard and not gcas_guard
    dist_nm = round(dist_m / METERS_PER_NM, 2)
    arrived = target.mode in ('navigate', 'approach') and dist_nm <= 0.6 and abs(alt_err) <= 600.0
    reason = 'gcas_pullup' if gcas_guard else ('stall_guard' if stall_guard else ('arrived' if arrived else f'track_{target.label}'))
    return (FlightControlCommand(roll_cmd=round(roll_cmd, 4), pitch_cmd=round(pitch_cmd, 4), throttle_cmd=round(thr_cmd, 4), airbrake=airbrake, desired_heading_deg=round(des_hdg, 1), desired_bank_deg=round(des_bank, 1), desired_pitch_deg=round(des_pitch, 1), distance_nm=dist_nm, arrived=arrived, mode=target.mode, reason=reason), PidState(heading_i=round(hdg_i, 4), alt_i=round(alt_i, 4), prev_heading_err=round(hdg_err, 3), prev_alt_err=round(alt_err, 2), prev_bank_deg=round(kin.bank_deg, 2), prev_pitch_deg=round(kin.pitch_deg, 2), has_prev=True, dodge_active=False, dodge_heading_deg=state.dodge_heading_deg, last_dispense_s=state.last_dispense_s))
