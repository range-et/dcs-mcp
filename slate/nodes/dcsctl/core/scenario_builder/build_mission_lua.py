def build_mission_lua(spec: ScenarioSpec, installed_aircraft: frozenset[str] | None = None) -> str:
    if spec.aircraft not in SUPPORTED:
        raise InvalidInputError(f'Unsupported scenario aircraft: {spec.aircraft!r}.')
    if installed_aircraft is not None and spec.aircraft not in installed_aircraft:
        raise InvalidInputError(f'Aircraft {spec.aircraft!r} is not installed in DCS Mods/aircraft.')
    if spec.bandit_aircraft and spec.bandit_aircraft not in SUPPORTED:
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
    else:
        px, py, hdg, balt0, wp_aid = float(af['x']), float(af['y']), float(af['heading']), float(af['alt']), (None if spec.start_mode in ('airborne', 'approach') else aid)
    p_alt = balt0 if fixed_alt is None else (balt0 + fixed_alt if spec.start_mode == 'approach' else fixed_alt)
    p_spd = 85.0 if (spec.start_mode == 'approach' and spec.aircraft in PROP_WARBIRDS) else p_spd
    sx, sy = px, py
    if spec.start_mode == 'approach':
        d = (5.0 if spec.use_carrier else 6.0) * METERS_PER_NM
        sx, sy = px - math.cos(hdg) * d, py - math.sin(hdg) * d
        p_pts = _lua_wp(1, 'Turning Point', 'Turning Point', p_alt, p_spd, sx, sy) + ', ' + _lua_wp(2, 'Land', 'Landing', balt0, 75.0, px, py, None if spec.use_carrier else aid, 180, link_uid)
    else:
        p_pts = _lua_wp(1, wp_type, wp_action, p_alt, p_spd, sx, sy, wp_aid, 0, link_uid)
    gun_pct = 0 if spec.weapons_mode == 'unarmed' else 100
    armed = spec.weapons_mode == 'combat'
    p_park = '1' if (spec.use_carrier and spec.start_mode in ('cold', 'hot', 'runway')) else (f"{af['parking']}:{af['parking_id']}" if (not spec.use_carrier and spec.start_mode in ('cold', 'hot')) else '')
    blue_groups = [_lua_group(1, 1, 'Joker-Player', 'CAP', sx, sy, p_pts, _lua_unit(1, 1, 'Joker-1-1', spec.aircraft, 'Player', p_alt, p_spd, sx, sy, hdg, gun_pct, armed, p_park))]
    gid, uid = 2, 2
    if spec.include_awacs:
        blue_groups.append(_lua_group(gid, gid, 'Overlord-AWACS', 'AWACS', px - 35000.0, py, _lua_wp(1, 'Turning Point', 'Turning Point', 8000.0, 180.0, px - 35000.0, py), _lua_unit(1, uid, 'Overlord-1-1', 'E-3A', 'High', 8000.0, 180.0, px - 35000.0, py, 0.0)))
        gid, uid = gid + 1, uid + 1
    if spec.include_tanker:
        blue_groups.append(_lua_group(gid, gid, 'Texaco-Tanker', 'Refueling', px - 20000.0, py + 15000.0, _lua_wp(1, 'Turning Point', 'Turning Point', 6000.0, 170.0, px - 20000.0, py + 15000.0), _lua_unit(1, uid, 'Texaco-1-1', 'KC-135', 'High', 6000.0, 170.0, px - 20000.0, py + 15000.0, 0.0)))
        gid, uid = gid + 1, uid + 1
    red_plane = ''
    if spec.bandit_aircraft:
        bx, balt = sx + spec.bandit_distance_nm * METERS_PER_NM, spec.bandit_altitude_ft * METERS_PER_FOOT
        b_pts = _lua_wp(1, 'Turning Point', 'Turning Point', balt, 220.0, bx, sy) + ', ' + _lua_wp(2, 'Turning Point', 'Turning Point', balt, 220.0, sx, sy, None, 300)
        b_u = ', '.join(_lua_unit(i, uid + i - 1, f'Bandit-1-{i}', spec.bandit_aircraft, 'Average', balt, 220.0, bx + (i - 1) * 150.0, sy + (i - 1) * 150.0, 3.1416, 100, armed) for i in range(1, spec.bandit_count + 1))
        red_plane = f'["plane"] = {{ ["group"] = {{ {_lua_group(1, gid, "Bandit-1", "CAP", bx, sy, b_pts, b_u)} }} }},'
    return _lua_mission_envelope(start_t, px, py, ', '.join(blue_groups), red_plane, _lua_weather(spec.weather, spec.wind_dir_deg), blue_ship)
