def _format_engine_sensors(context: FlightContext) -> list[str]:
    out: list[str] = []
    eng: list[str] = []
    if context.rpm_pct is not None:
        eng.append(f'RPM {context.rpm_pct:.0f}')
    if context.fuel_internal is not None:
        unit = 'lb' if context.sim == 'bms' else 'kg'
        eng.append(f'fuel {context.fuel_internal * 100:.0f}%' if context.fuel_internal <= 1.5 else f'fuel {context.fuel_internal:.0f} {unit}')
    if context.coolant_temp_c is not None:
        eng.append(f'temp {context.coolant_temp_c:.0f}C')
    if context.oil_temp_c is not None:
        eng.append(f'oil {context.oil_temp_c:.0f}C')
    if eng:
        out.append('Engine: ' + ', '.join(eng) + '.')
    if context.aircraft:
        caps = capabilities_for_aircraft(context.aircraft)
        if caps.sensor_note:
            out.append(f'Sensors: {caps.sensor_note}.')
    return out
