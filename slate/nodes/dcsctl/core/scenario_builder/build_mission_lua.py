def build_mission_lua(
    spec: ScenarioSpec, installed_aircraft: frozenset[str] | None = None
) -> str:
    if spec.aircraft not in SUPPORTED:
        raise InvalidInputError(f'Unsupported scenario aircraft: {spec.aircraft!r}.')
    if installed_aircraft is not None and spec.aircraft not in installed_aircraft:
        raise InvalidInputError(f'Aircraft {spec.aircraft!r} is not installed in DCS Mods/aircraft.')
    if spec.bandit_aircraft and spec.bandit_aircraft not in SUPPORTED and spec.bandit_aircraft not in RED_BOMBERS:
        raise InvalidInputError(f'Unsupported bandit aircraft: {spec.bandit_aircraft!r}.')
    if spec.use_carrier and spec.aircraft not in CARRIER_CAPABLE:
        raise InvalidInputError(f'Aircraft {spec.aircraft!r} is not carrier-capable.')
    af = CAUCASUS_AIRFIELDS[spec.airfield]
    aid = int(af['airdrome_id'])
    start_t = TIME_PRESETS_S[spec.time_of_day]
    wp_type, wp_action, fixed_alt, p_spd = START_MODE_WP[spec.start_mode]
    blue_ship = ''
    link_uid: int | None = None
    if spec.use_carrier:
        cx, cy, chdg = CARRIER_POS['x'], CARRIER_POS['y'], CARRIER_POS['heading']
        blue_ship = _lua_carrier_group(CARRIER_CAPABLE[spec.aircraft], 100, 100, cx, cy, chdg, CARRIER_POS['speed'])
        px, py, hdg, balt0, wp_aid, link_uid = cx, cy, chdg, 0.0, None, 100
    elif spec.ground_target == 'naval_ship':
        px, py, hdg, balt0, wp_aid = MARITIME_TARGET_POS['x'], MARITIME_TARGET_POS['y'], MARITIME_TARGET_POS['heading'], 0.0, None
    else:
        px, py, hdg, balt0, wp_aid = float(af['x']), float(af['y']), float(af['heading']), float(af['alt']), (None if spec.start_mode in ('airborne', 'approach') else aid)
    p_alt = balt0 if fixed_alt is None else (balt0 + fixed_alt if spec.start_mode == 'approach' else fixed_alt)
    p_spd = 85.0 if (spec.start_mode == 'approach' and spec.aircraft in PROP_WARBIRDS) else p_spd
    sx, sy = px, py
    if spec.ground_target == 'naval_ship' and not spec.use_carrier:
        d_sea = spec.target_distance_nm * METERS_PER_NM
        sx, sy = px - math.cos(hdg) * d_sea, py - math.sin(hdg) * d_sea
    if spec.start_mode == 'approach':
        d = (5.0 if spec.use_carrier else 6.0) * METERS_PER_NM
        sx, sy = px - math.cos(hdg) * d, py - math.sin(hdg) * d
        p_pts = _lua_wp(1, 'Turning Point', 'Turning Point', p_alt, p_spd, sx, sy) + ', ' + _lua_wp(2, 'Land', 'Landing', balt0, 75.0, px, py, None if spec.use_carrier else aid, 180, link_uid)
    else:
        p_pts = _lua_wp(1, wp_type, wp_action, p_alt, p_spd, sx, sy, wp_aid, 0, link_uid)
    gun_pct = 0 if spec.weapons_mode == 'unarmed' else 100
    armed = spec.weapons_mode == 'combat'
    p_park = '1' if (spec.use_carrier and spec.start_mode in ('cold', 'hot', 'runway')) else (f"{af['parking']}:{af['parking_id']}" if (not spec.use_carrier and spec.start_mode in ('cold', 'hot')) else '')
    player_grp = _lua_group(1, 1, 'Joker-Player', 'CAP', sx, sy, p_pts, _lua_unit(1, 1, 'Joker-1-1', spec.aircraft, 'Player', p_alt, p_spd, sx, sy, hdg, gun_pct, armed, p_park, spec.weapons_mode, spec.fuel_fraction))
    extra_blue, red_assets = _lua_aux_groups(spec, sx, sy, px, py, hdg, p_alt, armed)
    return _lua_mission_envelope(start_t, px, py, ', '.join([player_grp, *extra_blue]), red_assets, _lua_weather(spec.weather, spec.wind_dir_deg), blue_ship)
