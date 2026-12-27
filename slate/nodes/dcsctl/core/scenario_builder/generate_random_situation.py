def generate_random_situation(
    aircraft: str,
    seed: int,
    situation: str = "any",
) -> ScenarioSpec:
    if aircraft not in SUPPORTED:
        raise InvalidInputError(f'Unsupported scenario aircraft: {aircraft!r}.')
    rng = random.Random(seed)
    pool: list[SituationKind] = ['land_approach', 'airshow', 'cold_start', 'free_flight']
    if aircraft not in UNARMED_AIRCRAFT:
        pool.append('guns_dogfight')
    if aircraft in CARRIER_CAPABLE:
        pool.extend(['carrier_deck', 'carrier_approach'])
    if aircraft in BVR_CAPABLE:
        pool.append('bvr_intercept')
    valid_sits: tuple[SituationKind, ...] = ('free_flight', 'cold_start', 'land_approach', 'carrier_deck', 'carrier_approach', 'guns_dogfight', 'bvr_intercept', 'airshow')
    if situation in ('', 'any', 'random'):
        sit: SituationKind = rng.choice(pool)
    else:
        if situation not in valid_sits:
            raise InvalidInputError(f'Unsupported situation: {situation!r}.')
        sit = situation
    if sit in ('carrier_deck', 'carrier_approach') and aircraft not in CARRIER_CAPABLE:
        raise InvalidInputError(f'{aircraft} is not carrier-capable.')
    if sit == 'bvr_intercept' and aircraft not in BVR_CAPABLE:
        raise InvalidInputError(f'{aircraft} is not BVR-capable.')
    if sit == 'guns_dogfight' and aircraft in UNARMED_AIRCRAFT:
        raise InvalidInputError(f'{aircraft} is unarmed.')
    af: Literal['vaziani', 'batumi', 'kobuleti'] = rng.choice(('vaziani', 'batumi', 'kobuleti'))
    tod: Literal['dawn', 'morning', 'noon', 'sunset', 'dusk', 'night'] = rng.choice(('dawn', 'morning', 'noon', 'sunset', 'dusk', 'night'))
    wx: WeatherPreset = rng.choice(('clear', 'scattered', 'overcast', 'storm', 'windy', 'fog'))
    wdir = rng.randrange(0, 360, 15)
    bandits = WARBIRD_BANDITS if aircraft in WARBIRD_AIRCRAFT else MODERN_BANDITS
    if sit == 'land_approach':
        return ScenarioSpec(aircraft=aircraft, airfield=af, start_mode='approach', time_of_day=tod, weather=wx, wind_dir_deg=wdir, situation=sit, seed=seed, include_awacs=False)
    if sit == 'carrier_deck':
        return ScenarioSpec(aircraft=aircraft, airfield='batumi', start_mode=rng.choice(('cold', 'hot', 'runway')), time_of_day=tod, weather=wx, wind_dir_deg=180, situation=sit, use_carrier=True, seed=seed)
    if sit == 'carrier_approach':
        return ScenarioSpec(aircraft=aircraft, airfield='batumi', start_mode='approach', time_of_day=tod, weather=wx, wind_dir_deg=180, situation=sit, use_carrier=True, seed=seed, include_awacs=False)
    if sit == 'guns_dogfight':
        return ScenarioSpec(aircraft=aircraft, airfield=af, start_mode='airborne', time_of_day=tod, weather=rng.choice(('clear', 'scattered', 'overcast')), wind_dir_deg=wdir, situation=sit, weapons_mode='guns_only', seed=seed, bandit_aircraft=rng.choice(bandits), bandit_count=1, bandit_distance_nm=2.0, bandit_altitude_ft=15000.0)
    if sit == 'bvr_intercept':
        return ScenarioSpec(aircraft=aircraft, airfield=af, start_mode='airborne', time_of_day=tod, weather=wx, wind_dir_deg=wdir, situation=sit, weapons_mode='combat', seed=seed, bandit_aircraft=rng.choice(MODERN_BANDITS), bandit_count=rng.choice((1, 2)), bandit_distance_nm=40.0, bandit_altitude_ft=24000.0)
    if sit == 'airshow':
        return ScenarioSpec(aircraft=aircraft, airfield=rng.choice(('batumi', 'kobuleti')), start_mode=rng.choice(('runway', 'airborne')), time_of_day=rng.choice(('morning', 'noon', 'sunset')), weather=rng.choice(('clear', 'scattered')), wind_dir_deg=wdir, situation=sit, weapons_mode='unarmed', seed=seed, include_awacs=False)
    return ScenarioSpec(aircraft=aircraft, airfield=af, start_mode='cold' if sit == 'cold_start' else 'airborne', time_of_day=tod, weather=wx, wind_dir_deg=wdir, situation=sit, seed=seed)
