def evaluate_mission_sanity(spec: ScenarioSpec) -> CorpusVerdict:
    if spec.aircraft not in SUPPORTED:
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'unsupported_aircraft: {spec.aircraft}')
    if (spec.use_carrier or spec.situation in ('carrier_deck', 'carrier_approach')) and spec.aircraft not in CARRIER_CAPABLE:
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'non_carrier_on_carrier: {spec.aircraft} cannot operate from a carrier')
    if spec.aircraft in UNARMED_AIRCRAFT and spec.situation in ('guns_dogfight', 'bvr_intercept'):
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'unarmed_in_combat: {spec.aircraft} has no weapons')
    if spec.situation == 'bvr_intercept' and spec.aircraft not in BVR_CAPABLE:
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'non_bvr_in_bvr: {spec.aircraft} is not BVR-capable')
    if spec.bandit_aircraft and ((spec.aircraft in WARBIRD_AIRCRAFT) != (spec.bandit_aircraft in WARBIRD_AIRCRAFT)):
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'era_mismatch: {spec.aircraft} vs {spec.bandit_aircraft}')
    if spec.situation == 'airshow' and (spec.time_of_day in ('night', 'dusk') or spec.weather in ('storm', 'fog')):
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'night_or_imc_airshow: {spec.time_of_day}/{spec.weather} unsuitable for airshow')
    if spec.aircraft in WARBIRD_AIRCRAFT and spec.situation == 'land_approach' and spec.time_of_day == 'night' and spec.weather in ('storm', 'fog'):
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'warbird_night_imc: {spec.aircraft} lacks IFR avionics for night {spec.weather}')
    if spec.aircraft in ATTACK_AIRCRAFT and spec.situation == 'guns_dogfight' and spec.bandit_altitude_ft >= 22000.0:
        return CorpusVerdict(keep=False, score=0, category='pruned', reason=f'attack_jet_high_alt_dogfight: {spec.aircraft} at {int(spec.bandit_altitude_ft)} ft')
    tags: list[str] = [spec.situation, spec.time_of_day, spec.weather]
    if spec.situation in ('bvr_intercept', 'guns_dogfight'):
        tags.append('combat')
    if spec.use_carrier:
        tags.append('carrier')
    if spec.aircraft in CLICKABLE_AIRCRAFT:
        tags.append('clickable')
    return CorpusVerdict(keep=True, score=SITUATION_SCORES.get(spec.situation, 60), category=spec.situation, reason='ok', tags=tuple(tags))
