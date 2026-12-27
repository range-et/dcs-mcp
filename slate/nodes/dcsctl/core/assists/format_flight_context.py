def format_flight_context(context: FlightContext, threat: ThreatState | None = None, tactical_summary: str = '') -> str:
    lines: list[str] = []
    parts = ['AIRBORNE' if context.airborne else 'ON GROUND']
    if context.ias_kt is not None:
        parts.append(f'{round(context.ias_kt)} kt IAS')
    if context.altitude_agl_ft is not None:
        parts.append(f'{round(context.altitude_agl_ft)} ft AGL')
    if context.heading_deg is not None:
        parts.append(f'HDG {round(context.heading_deg) % 360:03d}')
    if context.gear_down is not None:
        parts.append('gear DOWN' if context.gear_down else 'gear UP')
    if context.speedbrake_out is not None:
        parts.append('speedbrake OUT' if context.speedbrake_out else 'speedbrake IN')
    if context.flaps_down is not None:
        parts.append('flaps DOWN' if context.flaps_down else 'flaps UP')
    if context.aoa_deg is not None:
        parts.append(f'AoA {context.aoa_deg:.1f} deg')
    if context.g_load is not None:
        parts.append(f'{context.g_load:.1f}G')
    if context.mach is not None:
        parts.append(f'M{context.mach:.2f}')
    if context.vertical_speed_fpm is not None:
        parts.append(f'VSI {round(context.vertical_speed_fpm):+d} fpm')
    lines.append('Flight state: ' + ', '.join(parts) + '.')
    lines.extend(_format_engine_sensors(context))
    sp: list[str] = []
    if context.gun_rounds is not None:
        sp.append(f'{context.gun_rounds} gun rounds')
    if context.missiles is not None:
        tag = ' (guns only)' if context.missiles == 0 and (context.gun_rounds or 0) > 0 else (f' ({context.stores})' if context.stores and context.stores != 'none' else '')
        sp.append(f'{context.missiles} missiles{tag}')
    if context.chaff is not None or context.flare is not None:
        c_s = '?' if context.chaff is None else str(context.chaff)
        f_s = '?' if context.flare is None else str(context.flare)
        sp.append(f'snares {c_s} chaff / {f_s} flare')
    if sp:
        lines.append('Stores: ' + ', '.join(sp) + '.')
    if threat is not None and (threat.missile_launch or threat.ir_threat or threat.radar_lock):
        ttag = 'MISSILE LAUNCH' if (threat.missile_launch or threat.ir_threat) else 'RADAR LOCK'
        rel = _relative_bearing_deg(threat.bearing_deg, threat.bearing_frame, context.heading_deg)
        clk = f' {(round(rel / 30.0) % 12) or 12} o-clock,' if rel is not None else ''
        frm = 'true' if threat.bearing_frame == 'compass' else 'rel'
        brg = f'{clk} {frm} {round(threat.bearing_deg) % 360:03d}' if threat.bearing_deg is not None else ''
        em = f' ({threat.emitters} emitters)' if threat.emitters > 1 else ''
        lines.append(f'Threat/RWR: {ttag}{brg}{em}.')
    if context.carrier_deck:
        lines.append(f'Carrier: {context.carrier_deck}.')
    if context.cockpit_notes:
        lines.append('Cockpit: ' + '; '.join(context.cockpit_notes) + '.')
    if tactical_summary.strip():
        lines.append('Tactical: ' + tactical_summary.strip())
    return '\n'.join(lines)
