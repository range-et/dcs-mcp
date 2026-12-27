def _lua_aux_groups(
    spec: ScenarioSpec,
    sx: float,
    sy: float,
    px: float,
    py: float,
    hdg: float,
    p_alt: float,
    armed: bool,
) -> tuple[list[str], str]:
    extra = []
    gid, uid = 2, 2
    if spec.include_awacs:
        ax, ay = px - 35000.0, py
        a_pts = _lua_wp(1, 'Turning Point', 'Turning Point', 8000.0, 180.0, ax, ay) + ', ' + _lua_wp(2, 'Turning Point', 'Turning Point', 8000.0, 180.0, ax, ay + 40000.0, None, 300)
        a_u = _lua_unit(1, uid, 'Overlord-1-1', 'E-3A', 'Average', 8000.0, 180.0, ax, ay, 0.0, 0, False)
        extra.append(_lua_group(gid, gid, 'Overlord-AWACS', 'AWACS', ax, ay, a_pts, a_u))
        gid, uid = gid + 1, uid + 1
    if spec.include_tanker:
        t_type = 'KC135MPRS' if spec.aircraft in DROGUE_AAR_AIRCRAFT else 'KC-135'
        if spec.situation == 'aar_tanker':
            tx = sx + math.cos(hdg) * 3.0 * METERS_PER_NM
            ty = sy + math.sin(hdg) * 3.0 * METERS_PER_NM
            ta = p_alt
            th = hdg
        else:
            tx = px - 20000.0
            ty = py + 15000.0
            ta = 6000.0
            th = 0.0
        t_pts = _lua_wp(1, 'Turning Point', 'Turning Point', ta, 180.0, tx, ty) + ', ' + _lua_wp(2, 'Turning Point', 'Turning Point', ta, 180.0, tx + math.cos(th) * 40000.0, ty + math.sin(th) * 40000.0, None, 300)
        t_u = _lua_unit(1, uid, 'Texaco-1-1', t_type, 'Average', ta, 180.0, tx, ty, th, 0, False)
        extra.append(_lua_group(gid, gid, 'Texaco-Tanker', 'Refueling', tx, ty, t_pts, t_u))
        gid, uid = gid + 1, uid + 1
    red_lua = ''
    if spec.bandit_aircraft:
        dist_m = spec.bandit_distance_nm * METERS_PER_NM
        bx = sx + math.cos(hdg) * dist_m
        by = sy + math.sin(hdg) * dist_m
        balt = spec.bandit_altitude_ft * METERS_PER_FOOT
        b_hdg = (hdg + math.pi) % (2.0 * math.pi)
        b_spd = 125.0 if spec.bandit_aircraft in PROP_WARBIRDS else 220.0
        b_armed = armed or spec.weapons_mode == 'wvr_missile'
        b_mode = spec.weapons_mode if spec.weapons_mode in ('combat', 'wvr_missile') else ('combat' if armed else 'guns_only')
        b_pts = _lua_wp(1, 'Turning Point', 'Turning Point', balt, b_spd, bx, by) + ', ' + _lua_wp(2, 'Turning Point', 'Turning Point', balt, b_spd, sx, sy, None, 300)
        b_u = ', '.join(_lua_unit(i, uid + i - 1, f'Bandit-1-{i}', spec.bandit_aircraft, 'Average', balt, b_spd, bx + (i - 1) * 150.0, by + (i - 1) * 150.0, b_hdg, 100, b_armed, '', b_mode) for i in range(1, spec.bandit_count + 1))
        red_lua = f'["plane"] = {{ ["group"] = {{ {_lua_group(1, gid, "Bandit-1", "CAP", bx, by, b_pts, b_u)} }} }}, '
        gid, uid = gid + 1, uid + spec.bandit_count
    if spec.ground_target:
        gx, gy = 0.0, 0.0
        if spec.ground_target == 'naval_ship' and spec.use_carrier:
            gx, gy = MARITIME_TARGET_POS['x'], MARITIME_TARGET_POS['y']
        elif spec.ground_target == 'naval_ship':
            gx, gy = px, py
        else:
            gx = sx + math.cos(hdg) * spec.target_distance_nm * METERS_PER_NM
            gy = sy + math.sin(hdg) * spec.target_distance_nm * METERS_PER_NM
        red_lua += _lua_red_threats(spec.ground_target, gid, uid, gx, gy, hdg)
    return extra, red_lua
