def plan_power_mode(aircraft: str, mode: str) -> PowerPlan:
    norm = normalize_power_mode(mode)
    if norm is None:
        raise ValueError(f'Unknown power mode: {mode!r}. Use combat, climb, cruise, max continuous, radiators auto, approach, takeoff, or idle.')
    caps = capabilities_for_aircraft(aircraft)
    ab = aircraft in AFTERBURNING
    if caps.is_warbird:
        raw_steps, summary = WARBIRD_PRESET_SPECS[norm]
        steps = tuple(PowerStep(control_query=q, value=v, note=n) for q, v, n in raw_steps)
        return PowerPlan(aircraft=aircraft, mode=norm, steps=steps, summary=summary)
    if norm in ('radiators_auto', 'radiators_open'):
        return PowerPlan(aircraft=aircraft, mode=norm, steps=(), summary=f'{aircraft} has no manual radiator flaps.')
    if norm == 'approach' and caps.has_autothrottle:
        q = 'APC' if aircraft == 'A-4E-C' else ('Autothrust' if aircraft == 'Su-33' else ('ATC Engage/Disengage' if aircraft == 'FA-18C_hornet' else 'Auto Throttle'))
        v: int | float | str | None = 2 if aircraft == 'A-4E-C' else None
        note = '' if v is not None else 'toggle_autothrottle'
        summary = f'{aircraft} approach APC engaged.' if v is not None else f'{aircraft} approach auto-throttle toggled (toggle-only; verify cockpit cue).'
        return PowerPlan(aircraft=aircraft, mode=norm, steps=(PowerStep(control_query=q, value=v, note=note),), summary=summary)
    jet_axis: dict[PowerMode, tuple[float, str]] = {
        'combat': (-1.0, 'MAX AB' if ab else '100% MIL'),
        'takeoff': (-0.65 if ab else -1.0, 'MIL dry'),
        'climb': (-0.60 if ab else -0.85, 'climb power'),
        'max_continuous': (-0.60 if ab else -0.85, 'max continuous dry'),
        'cruise': (-0.40 if ab else -0.50, 'cruise power'),
        'approach': (-0.10, 'approach throttle'),
        'idle': (1.0, 'flight idle')
    }
    ax, desc = jet_axis[norm]
    return PowerPlan(aircraft=aircraft, mode=norm, steps=(PowerStep(control_query='Throttle Both', value=ax, note=desc),), summary=f'{aircraft} {desc} set (throttle axis {ax:+.2f}).')
