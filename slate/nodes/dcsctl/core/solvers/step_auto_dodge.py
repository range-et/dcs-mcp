def step_auto_dodge(ctx: FlightContext, kin: Kinematics3D, threat: ThreatState, state: PidState, now_s: float = 10.0) -> tuple[FlightControlCommand | None, AssistDecision, PidState]:
    cms = decide_auto_cms(ctx, threat, state.last_dispense_s, now_s, profile=CombatBrainProfile())
    next_disp = now_s if cms.action != 'none' else state.last_dispense_s
    if not (kin.airborne and threat.missile_launch):
        nxt = state.model_copy(update={'dodge_active': False, 'last_dispense_s': next_disp})
        return (None, cms, nxt)
    brg = threat.bearing_deg
    chk = (kin.heading_deg, kin.bank_deg, kin.pitch_deg) + ((brg,) if brg is not None else ()) + ((kin.altitude_agl_ft,) if kin.altitude_agl_ft is not None else ())
    if not all(math.isfinite(float(v)) for v in chk):
        nxt = state.model_copy(update={'dodge_active': False, 'last_dispense_s': next_disp})
        return (FlightControlCommand(mode='evade', reason='invalid_telemetry'), cms, nxt)
    if brg is None:
        rel = 0.0
    elif threat.bearing_frame == 'compass':
        rel = ((brg - kin.heading_deg + 540.0) % 360.0) - 180.0
    else:
        rel = ((brg + 180.0) % 360.0) - 180.0
    abs_th = (kin.heading_deg + rel) % 360.0
    h_right = (abs_th + 90.0) % 360.0
    h_left = (abs_th - 90.0) % 360.0
    e_right = ((h_right - kin.heading_deg + 540.0) % 360.0) - 180.0
    e_left = ((h_left - kin.heading_deg + 540.0) % 360.0) - 180.0
    des_hdg, turn_err = (h_right, e_right) if abs(e_right) <= abs(e_left) else (h_left, e_left)
    des_bank = max(-60.0, min(60.0, turn_err * 1.6))
    bank_err = ((des_bank - kin.bank_deg + 180.0) % 360.0) - 180.0
    roll_cmd = max(-0.45, min(0.45, bank_err * 0.012))
    low_agl = kin.altitude_agl_ft is None or kin.altitude_agl_ft < DODGE_AGL_FLOOR_FT
    des_pitch = 4.0 if low_agl else -5.0
    pull = 0.25 if 35.0 <= abs(kin.bank_deg) <= 85.0 else 0.0
    pitch_cmd = 0.0 if abs(kin.bank_deg) > 85.0 else max(-0.4, min(0.55, (des_pitch - kin.pitch_deg) * 0.025 + pull))
    thr_cmd = 0.35 if (threat.ir_threat and not threat.radar_lock) else 1.0
    reason = 'auto_dodge_ir_break' if (threat.ir_threat and not threat.radar_lock) else 'auto_dodge_radar_notch'
    cmd = FlightControlCommand(roll_cmd=round(roll_cmd, 4), pitch_cmd=round(pitch_cmd, 4), throttle_cmd=thr_cmd, airbrake=False, desired_heading_deg=round(des_hdg, 1), desired_bank_deg=round(des_bank, 1), desired_pitch_deg=des_pitch, distance_nm=0.0, arrived=False, mode='evade', reason=reason)
    nxt = state.model_copy(update={'dodge_active': True, 'dodge_heading_deg': round(des_hdg, 1), 'prev_bank_deg': round(kin.bank_deg, 2), 'prev_pitch_deg': round(kin.pitch_deg, 2), 'has_prev': True, 'last_dispense_s': next_disp})
    return (cmd, cms, nxt)
