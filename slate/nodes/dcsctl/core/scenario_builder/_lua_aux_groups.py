def _lua_aux_groups(spec: ScenarioSpec, sx: float, sy: float, px: float, py: float, hdg: float, p_alt: float, armed: bool) -> tuple[list[str], str]:
    extra: list[str] = []
    gid, uid = 2, 2
    if spec.include_awacs:
        extra.append(_lua_group(gid, gid, 'Overlord-AWACS', 'AWACS', px - 35000.0, py, _lua_wp(1, 'Turning Point', 'Turning Point', 8000.0, 180.0, px - 35000.0, py), _lua_unit(1, uid, 'Overlord-1-1', 'E-3A', 'High', 8000.0, 180.0, px - 35000.0, py, 0.0)))
        gid, uid = gid + 1, uid + 1
    if spec.include_tanker:
        t_type = 'KC135MPRS' if spec.aircraft in DROGUE_AAR_AIRCRAFT else 'KC-135'
        tx, ty, ta, th = (sx + math.cos(hdg) * 3.0 * METERS_PER_NM, sy + math.sin(hdg) * 3.0 * METERS_PER_NM, p_alt, hdg) if spec.situation == 'aar_tanker' else (px - 20000.0, py + 15000.0, 6000.0, 0.0)
        extra.append(_lua_group(gid, gid, 'Texaco-Tanker', 'Refueling', tx, ty, _lua_wp(1, 'Turning Point', 'Turning Point', ta, 170.0, tx, ty), _lua_unit(1, uid, 'Texaco-1-1', t_type, 'High', ta, 170.0, tx, ty, th)))
        gid, uid = gid + 1, uid + 1
    red_lua = ''
    if spec.bandit_aircraft:
        bx, balt = sx + spec.bandit_distance_nm * METERS_PER_NM, spec.bandit_altitude_ft * METERS_PER_FOOT
        b_pts = _lua_wp(1, 'Turning Point', 'Turning Point', balt, 220.0, bx, sy) + ', ' + _lua_wp(2, 'Turning Point', 'Turning Point', balt, 220.0, sx, sy, None, 300)
        b_u = ', '.join(_lua_unit(i, uid + i - 1, f'Bandit-1-{i}', spec.bandit_aircraft, 'Average', balt, 220.0, bx + (i - 1) * 150.0, sy + (i - 1) * 150.0, 3.1416, 100, armed) for i in range(1, spec.bandit_count + 1))
        red_lua = f'["plane"] = {{ ["group"] = {{ {_lua_group(1, gid, "Bandit-1", "CAP", bx, sy, b_pts, b_u)} }} }}, '
        gid, uid = gid + 1, uid + spec.bandit_count
    if spec.ground_target:
        gx, gy = (px, py) if spec.ground_target == 'naval_ship' else (sx + math.cos(hdg) * spec.target_distance_nm * METERS_PER_NM, sy + math.sin(hdg) * spec.target_distance_nm * METERS_PER_NM)
        red_lua += _lua_red_threats(spec.ground_target, gid, uid, gx, gy, hdg)
    return extra, red_lua
