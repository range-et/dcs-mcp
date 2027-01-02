def summarize_telemetry_trends(ring: tuple[TelemetrySample, ...]) -> TrendSummary:
    if not ring:
        return TrendSummary()
    first, last = ring[0], ring[-1]
    win = round(max(0.0, last.timestamp_s - first.timestamp_s), 1)
    ias_d: float | None = round((last.context.ias_kt - first.context.ias_kt), 1) if (first.context.ias_kt is not None and last.context.ias_kt is not None) else None
    agl_d: float | None = round((last.context.altitude_agl_ft - first.context.altitude_agl_ft), 0) if (first.context.altitude_agl_ft is not None and last.context.altitude_agl_ft is not None) else None
    pitch_d: float | None = round((last.pitch_deg - first.pitch_deg), 1) if (first.pitch_deg is not None and last.pitch_deg is not None) else None
    brngs = [s.nearest_bandit_nm for s in ring if s.nearest_bandit_nm is not None]
    bandit_d: float | None = round(brngs[-1] - brngs[0], 1) if len(brngs) >= 2 else None
    threat_ts = [s.timestamp_s for s in ring if s.threat.missile_launch or s.threat.ir_threat or s.threat.radar_lock]
    recent_t = round(max(0.0, last.timestamp_s - max(threat_ts)), 1) if threat_ts else None
    warn = ''
    agl = last.context.altitude_agl_ft
    vsi = last.context.vertical_speed_fpm
    if last.context.airborne and last.pitch_deg is not None and last.pitch_deg >= 25.0 and ias_d is not None and ias_d <= -15.0 and (agl is None or agl < 2000.0):
        warn = 'High pitch with decaying airspeed — lower nose, full power!'
    elif last.context.airborne and agl is not None and agl < 800.0 and vsi is not None and vsi <= -1800.0:
        warn = 'High sink rate near terrain — pull up!'
    return TrendSummary(window_s=win, sample_count=len(ring), ias_delta_kt=ias_d, agl_delta_ft=agl_d, pitch_delta_deg=pitch_d, pitch_deg=last.pitch_deg, bandit_range_delta_nm=bandit_d, recent_threat_s=recent_t, envelope_warning=warn)
