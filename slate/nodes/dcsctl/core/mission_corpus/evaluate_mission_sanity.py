def evaluate_mission_sanity(spec: ScenarioSpec) -> CorpusVerdict:
    ac, sit = spec.aircraft, spec.situation
    checks = (
        (ac not in SUPPORTED, f'unsupported_aircraft: {ac}'),
        ((spec.use_carrier or sit in CARRIER_SITUATIONS) and ac not in CARRIER_CAPABLE, f'non_carrier_on_carrier: {ac} cannot operate from a carrier'),
        (ac in UNARMED_AIRCRAFT and sit in COMBAT_SITUATIONS, f'unarmed_in_combat: {ac} has no weapons'),
        (sit == 'bvr_intercept' and ac not in BVR_CAPABLE, f'non_bvr_in_bvr: {ac} is not BVR-capable'),
        (sit == 'bfm_fox2' and ac not in WVR_MISSILE_CAPABLE, f'no_wvr_missiles: {ac} lacks WVR missiles'),
        (sit == 'ag_cas_strike' and ac not in AG_CAPABLE, f'no_ag_capability: {ac} lacks air-to-ground weapons'),
        (sit == 'tgp_lgb_strike' and ac not in TGP_LGB_CAPABLE, f'no_tgp_lgb_capability: {ac} lacks targeting pod or laser designator'),
        (sit == 'sead_strike' and ac not in SEAD_CAPABLE, f'no_sead_capability: {ac} lacks SEAD capability'),
        (sit == 'anti_ship_strike' and ac not in ANTI_SHIP_CAPABLE, f'no_anti_ship_capability: {ac} lacks anti-ship capability'),
        (sit == 'aar_tanker' and ac not in AAR_CAPABLE, f'no_aar_capability: {ac} lacks aerial refueling'),
        (sit == 'bomber_intercept' and ac not in BOMBER_INTERCEPT_CAPABLE, f'no_high_alt_intercept: {ac} lacks high-alt intercept'),
        (sit == 'carrier_case3_night' and (spec.time_of_day != 'night' or spec.weather not in ('overcast', 'storm', 'fog')), f'not_case3_night_imc: {spec.time_of_day}/{spec.weather}'),
        (bool(spec.bandit_aircraft) and spec.bandit_aircraft not in RED_BOMBERS and ((ac in WARBIRD_AIRCRAFT) != (spec.bandit_aircraft in WARBIRD_AIRCRAFT)), f'era_mismatch: {ac} vs {spec.bandit_aircraft}'),
        (sit == 'airshow' and (spec.time_of_day in ('night', 'dusk') or spec.weather in ('storm', 'fog')), f'night_or_imc_airshow: {spec.time_of_day}/{spec.weather} unsuitable for airshow'),
        (ac in WARBIRD_AIRCRAFT and sit == 'land_approach' and spec.time_of_day == 'night' and spec.weather in ('storm', 'fog'), f'warbird_night_imc: {ac} lacks IFR avionics for night {spec.weather}'),
        (ac in ATTACK_AIRCRAFT and sit == 'guns_dogfight' and spec.bandit_altitude_ft >= 22000.0, f'attack_jet_high_alt_dogfight: {ac} at {int(spec.bandit_altitude_ft)} ft')
    )
    for bad, reason in checks:
        if bad:
            return CorpusVerdict(keep=False, score=0, category='pruned', reason=reason)
    tags: list[str] = [sit, spec.time_of_day, spec.weather]
    if sit in COMBAT_SITUATIONS:
        tags.append('combat')
    if spec.use_carrier:
        tags.append('carrier')
    if ac in CLICKABLE_AIRCRAFT:
        tags.append('clickable')
    return CorpusVerdict(keep=True, score=SITUATION_SCORES.get(sit, 60), category=sit, reason='ok', tags=tuple(tags))
