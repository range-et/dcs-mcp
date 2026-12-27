def propose_corpus_candidate(seed: int, aircraft_csv: str = "") -> ScenarioSpec:
    pool = tuple(p.strip() for p in aircraft_csv.split(',') if p.strip()) or DEFAULT_CORPUS_AIRCRAFT
    rng = random.Random(seed)
    ac = rng.choice(pool)
    sit = rng.choice(CORPUS_SITUATIONS)
    af = rng.choice(CORPUS_AIRFIELDS)
    tod = rng.choice(CORPUS_TIMES)
    wx = rng.choice(CORPUS_WEATHER)
    wdir = rng.randrange(0, 360, 15)
    if sit == 'bvr_intercept':
        bandit = rng.choice(ALL_BANDITS if rng.random() < 0.15 else MODERN_BANDITS)
        return ScenarioSpec(
            aircraft=ac, airfield=af, start_mode='airborne', time_of_day=tod,
            weather=wx, wind_dir_deg=wdir, situation=sit, weapons_mode='combat',
            seed=seed, bandit_aircraft=bandit, bandit_count=rng.choice((1, 2)),
            bandit_distance_nm=float(rng.choice((25, 35, 45, 60))),
            bandit_altitude_ft=float(rng.choice((18000, 22000, 26000, 30000)))
        )
    if sit == 'guns_dogfight':
        bandits = WARBIRD_BANDITS if ac in WARBIRD_AIRCRAFT and rng.random() < 0.8 else (
            ALL_BANDITS if rng.random() < 0.15 else MODERN_BANDITS
        )
        return ScenarioSpec(
            aircraft=ac, airfield=af, start_mode='airborne', time_of_day=tod,
            weather=wx, wind_dir_deg=wdir, situation=sit, weapons_mode='guns_only',
            seed=seed, bandit_aircraft=rng.choice(bandits), bandit_count=1,
            bandit_distance_nm=float(rng.choice((2, 3, 4))),
            bandit_altitude_ft=float(rng.choice((10000, 15000, 20000, 25000)))
        )
    if sit == 'carrier_approach':
        return ScenarioSpec(
            aircraft=ac, airfield='batumi', start_mode='approach', time_of_day=tod,
            weather=wx, wind_dir_deg=180, situation=sit, use_carrier=True,
            seed=seed, include_awacs=False
        )
    if sit == 'carrier_deck':
        return ScenarioSpec(
            aircraft=ac, airfield='batumi', start_mode=rng.choice(('cold', 'hot', 'runway')),
            time_of_day=tod, weather=wx, wind_dir_deg=180, situation=sit,
            use_carrier=True, seed=seed
        )
    if sit == 'land_approach':
        return ScenarioSpec(
            aircraft=ac, airfield=af, start_mode='approach', time_of_day=tod,
            weather=wx, wind_dir_deg=wdir, situation=sit, seed=seed, include_awacs=False
        )
    if sit == 'airshow':
        return ScenarioSpec(
            aircraft=ac, airfield=rng.choice(('batumi', 'kobuleti')),
            start_mode=rng.choice(('runway', 'airborne')), time_of_day=tod,
            weather=wx, wind_dir_deg=wdir, situation=sit, weapons_mode='unarmed',
            seed=seed, include_awacs=False
        )
    return ScenarioSpec(
        aircraft=ac, airfield=af, start_mode='cold' if sit == 'cold_start' else 'airborne',
        time_of_day=tod, weather=wx, wind_dir_deg=wdir, situation=sit, seed=seed
    )
