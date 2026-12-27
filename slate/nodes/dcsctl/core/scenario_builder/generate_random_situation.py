def generate_random_situation(
    aircraft: str,
    seed: int,
    situation: str = "any",
) -> ScenarioSpec:
    if aircraft not in SUPPORTED:
        raise InvalidInputError(f'Unsupported scenario aircraft: {aircraft!r}.')
    caps: dict[SituationKind, tuple[bool, str]] = {
        'carrier_deck': (aircraft in CARRIER_CAPABLE, f'{aircraft} is not carrier-capable.'),
        'carrier_approach': (aircraft in CARRIER_CAPABLE, f'{aircraft} is not carrier-capable.'),
        'carrier_case3_night': (aircraft in CARRIER_CAPABLE, f'{aircraft} is not carrier-capable.'),
        'guns_dogfight': (aircraft not in UNARMED_AIRCRAFT, f'{aircraft} is unarmed.'),
        'bfm_fox2': (aircraft in WVR_MISSILE_CAPABLE, f'{aircraft} lacks WVR missiles.'),
        'bvr_intercept': (aircraft in BVR_CAPABLE, f'{aircraft} is not BVR-capable.'),
        'bomber_intercept': (aircraft in BOMBER_INTERCEPT_CAPABLE, f'{aircraft} lacks high-altitude intercept capability.'),
        'ag_cas_strike': (aircraft in AG_CAPABLE, f'{aircraft} lacks air-to-ground capability.'),
        'tgp_lgb_strike': (aircraft in TGP_LGB_CAPABLE, f'{aircraft} lacks targeting pod or laser designator.'),
        'sead_strike': (aircraft in SEAD_CAPABLE, f'{aircraft} lacks SEAD capability.'),
        'anti_ship_strike': (aircraft in ANTI_SHIP_CAPABLE, f'{aircraft} lacks anti-ship capability.'),
        'aar_tanker': (aircraft in AAR_CAPABLE, f'{aircraft} lacks aerial refueling capability.')
    }
    rng = random.Random(seed)
    pool: list[SituationKind] = [s for s in ALL_SITUATIONS if caps.get(s, (True, ''))[0]]
    if situation in ('', 'any', 'random'):
        sit: SituationKind = rng.choice(pool)
    else:
        if situation not in ALL_SITUATIONS:
            raise InvalidInputError(f'Unsupported situation: {situation!r}.')
        sit = situation
        ok, msg = caps.get(sit, (True, ''))
        if not ok:
            raise InvalidInputError(msg)
    af: Literal['vaziani', 'batumi', 'kobuleti'] = rng.choice(('vaziani', 'batumi', 'kobuleti'))
    tod: Literal['dawn', 'morning', 'noon', 'sunset', 'dusk', 'night'] = rng.choice(('dawn', 'morning', 'noon', 'sunset', 'dusk', 'night'))
    wx: WeatherPreset = rng.choice(('clear', 'scattered', 'overcast', 'storm', 'windy', 'fog'))
    wdir = rng.randrange(0, 360, 15)
    return build_situation_spec(aircraft, sit, seed, af, tod, wx, wdir, unconstrained=False)
