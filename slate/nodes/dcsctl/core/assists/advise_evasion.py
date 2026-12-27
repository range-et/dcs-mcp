def advise_evasion(
    context: FlightContext,
    threat: ThreatState,
    min_dive_agl_ft: float = 1500.0,
) -> str:
    if not (threat.missile_launch or threat.ir_threat or threat.radar_lock):
        return ''
    rel = _relative_bearing_deg(threat.bearing_deg, threat.bearing_frame, context.heading_deg)
    clk = ((round(rel / 30.0) % 12) or 12) if rel is not None else 0
    if threat.missile_launch or threat.ir_threat:
        if rel is None:
            return 'defend!'
        if abs(rel) < 20.0:
            low_alt = context.altitude_agl_ft is not None and context.altitude_agl_ft < min_dive_agl_ft
            return "12 o'clock — break right, watch altitude!" if low_alt else "12 o'clock — break right and dive!"
        if abs(rel) > 150.0:
            return "6 o'clock — break hard left!"
        return f"{clk} o'clock — break {'right' if rel > 0.0 else 'left'}!"
    if rel is None:
        return 'check six and notch!'
    side = 'left' if (0.0 <= rel < 75.0) or (rel < -105.0) else 'right'
    if 75.0 <= abs(rel) <= 105.0:
        return f"{clk} o'clock — hold the notch!"
    return f"{clk} o'clock — turn {side} to notch!"
