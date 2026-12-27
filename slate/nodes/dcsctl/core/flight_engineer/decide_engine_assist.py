def decide_engine_assist(context: FlightContext, last_alert_at: float, now: float, enabled: bool = True, profile: EngineAssistProfile | None = None) -> EngineAssistDecision:
    prof = profile if profile is not None else EngineAssistProfile()
    if not enabled or context.sim == 'nuclear_option' or context.paused or context.multiplayer or not context.airborne or (now - last_alert_at < prof.cooldown_s):
        return EngineAssistDecision(action='none', reason='inactive')
    caps = capabilities_for_aircraft(context.aircraft)
    hot_coolant = context.coolant_temp_c is not None and context.coolant_temp_c >= prof.coolant_warn_c
    hot_oil = context.oil_temp_c is not None and context.oil_temp_c >= prof.oil_warn_c
    if caps.is_warbird and (hot_coolant or hot_oil):
        act: EngineActionKind = 'radiators_open' if prof.auto_radiators else 'advisory'
        verb = 'opening radiators' if prof.auto_radiators else 'open radiators manually'
        msg = f'Coolant hot — {verb}, ease manifold pressure!' if hot_coolant else f'Oil hot — {verb}, reduce power!'
        return EngineAssistDecision(action=act, callout=msg, reason='thermal_overheat')
    if context.aoa_deg is not None and context.ias_kt is not None and context.aoa_deg >= prof.high_aoa_deg and context.ias_kt < prof.slow_ias_kt:
        return EngineAssistDecision(action='advisory', callout='High AoA, slow — unload and build corner speed!', reason='low_energy')
    fuel = context.fuel_internal
    if fuel is not None:
        kg = fuel if context.sim == 'bms' else normalize_fuel_kg(fuel, context.aircraft)
        bingo = (0.0 <= kg <= prof.bingo_fuel) if kg is not None else ((5.0 < fuel <= prof.bingo_fuel) or (0.0 <= fuel <= 0.12))
        if bingo:
            return EngineAssistDecision(action='advisory', callout='Bingo fuel — check nearest divert!', reason='bingo_fuel')
    return EngineAssistDecision(action='none', reason='nominal')
