def build_situation_spec(
    aircraft: str,
    sit: SituationKind,
    seed: int,
    af: Literal["vaziani", "batumi", "kobuleti"],
    tod: Literal["dawn", "morning", "noon", "sunset", "dusk", "night"],
    wx: WeatherPreset,
    wdir: int,
    unconstrained: bool = False,
) -> ScenarioSpec:
    rng = random.Random(seed ^ 0x5A5A)
    all_b = MODERN_BANDITS + WARBIRD_BANDITS
    kw: dict[str, Any] = {
        'aircraft': aircraft,
        'airfield': af,
        'start_mode': 'airborne',
        'time_of_day': tod,
        'weather': wx,
        'wind_dir_deg': wdir,
        'situation': sit,
        'seed': seed,
    }
    kw.update(SITUATION_DEFAULTS.get(sit, {}))
    if sit == 'carrier_deck':
        kw.update(airfield='batumi', start_mode=rng.choice(('cold', 'hot', 'runway')), wind_dir_deg=180, use_carrier=True)
    elif sit in ('carrier_approach', 'carrier_case3_night'):
        kw.update(airfield='batumi', start_mode='approach', wind_dir_deg=180, use_carrier=True, include_awacs=False)
        if sit == 'carrier_case3_night' and not unconstrained:
            kw.update(time_of_day='night', weather=rng.choice(('overcast', 'storm', 'fog')))
    elif sit == 'guns_dogfight':
        b_pool = WARBIRD_BANDITS if (aircraft in WARBIRD_AIRCRAFT and (not unconstrained or rng.random() < 0.8)) else (all_b if (unconstrained and rng.random() < 0.15) else MODERN_BANDITS)
        kw.update(weapons_mode='guns_only', weather=wx if unconstrained else rng.choice(('clear', 'scattered', 'overcast')), bandit_aircraft=rng.choice(b_pool), bandit_count=1, bandit_distance_nm=float(rng.choice((2, 3, 4))) if unconstrained else 2.0, bandit_altitude_ft=float(rng.choice((10000, 15000, 20000, 25000))) if unconstrained else 15000.0)
    elif sit == 'bfm_fox2':
        kw.update(weather=wx if unconstrained else rng.choice(('clear', 'scattered', 'overcast')), bandit_aircraft=rng.choice(MODERN_BANDITS))
    elif sit == 'bvr_intercept':
        b_pool = all_b if (unconstrained and rng.random() < 0.15) else MODERN_BANDITS
        kw.update(weapons_mode='combat', bandit_aircraft=rng.choice(b_pool), bandit_count=rng.choice((1, 2)), bandit_distance_nm=float(rng.choice((25, 35, 45, 60))) if unconstrained else 40.0, bandit_altitude_ft=float(rng.choice((18000, 22000, 26000, 30000))) if unconstrained else 24000.0)
    elif sit == 'airshow':
        kw.update(airfield=rng.choice(('batumi', 'kobuleti')), start_mode=rng.choice(('runway', 'airborne')), time_of_day=tod if unconstrained else rng.choice(('morning', 'noon', 'sunset')), weather=wx if unconstrained else rng.choice(('clear', 'scattered')), weapons_mode='unarmed', include_awacs=False)
    return ScenarioSpec(**kw)
