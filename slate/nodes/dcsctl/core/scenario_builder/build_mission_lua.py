def build_mission_lua(spec: ScenarioSpec) -> str:
    if spec.aircraft not in SUPPORTED:
        raise InvalidInputError(
            f"Unsupported scenario aircraft: {spec.aircraft!r}. Must be an installed DCS module."
        )
    if spec.bandit_aircraft and spec.bandit_aircraft not in SUPPORTED:
        raise InvalidInputError(f"Unsupported bandit aircraft: {spec.bandit_aircraft!r}.")
    af = CAUCASUS_AIRFIELDS[spec.airfield]
    aid, px, py = int(af["airdrome_id"]), float(af["x"]), float(af["y"])
    heading, start_t = float(af["heading"]), TIME_PRESETS_S[spec.time_of_day]
    wp_type, wp_action, fixed_alt, p_spd = START_MODE_WP[spec.start_mode]
    p_alt = float(af["alt"]) if fixed_alt is None else fixed_alt
    wp_aid = None if spec.start_mode == "airborne" else aid
    p_wp = _lua_wp(1, wp_type, wp_action, p_alt, p_spd, px, py, wp_aid)
    p_unit = _lua_unit(1, 1, "Joker-1-1", spec.aircraft, "Player", p_alt, p_spd, px, py, heading)
    blue_groups = [_lua_group(1, 1, "Joker-Player", "CAP", px, py, p_wp, p_unit)]
    gid, uid = 2, 2
    if spec.include_awacs:
        ax, ay = px - 35000.0, py
        a_wp = _lua_wp(1, "Turning Point", "Turning Point", 8000.0, 180.0, ax, ay)
        a_unit = _lua_unit(1, uid, "Overlord-1-1", "E-3A", "High", 8000.0, 180.0, ax, ay, 0.0)
        blue_groups.append(_lua_group(gid, gid, "Overlord-AWACS", "AWACS", ax, ay, a_wp, a_unit))
        gid, uid = gid + 1, uid + 1
    if spec.include_tanker:
        tx, ty = px - 20000.0, py + 15000.0
        t_wp = _lua_wp(1, "Turning Point", "Turning Point", 6000.0, 170.0, tx, ty)
        t_unit = _lua_unit(1, uid, "Texaco-1-1", "KC-135", "High", 6000.0, 170.0, tx, ty, 0.0)
        blue_groups.append(_lua_group(gid, gid, "Texaco-Tanker", "Refueling", tx, ty, t_wp, t_unit))
        gid, uid = gid + 1, uid + 1
    red_plane = ""
    if spec.bandit_aircraft:
        bx, balt = (
            px + spec.bandit_distance_nm * METERS_PER_NM,
            spec.bandit_altitude_ft * METERS_PER_FOOT,
        )
        b_pts = (
            _lua_wp(1, "Turning Point", "Turning Point", balt, 220.0, bx, py)
            + ", "
            + _lua_wp(2, "Turning Point", "Turning Point", balt, 220.0, px, py, None, 300)
        )
        b_units = ", ".join(
            _lua_unit(
                i,
                uid + i - 1,
                f"Bandit-1-{i}",
                spec.bandit_aircraft,
                "Average",
                balt,
                220.0,
                bx + (i - 1) * 150.0,
                py + (i - 1) * 150.0,
                3.1416,
            )
            for i in range(1, spec.bandit_count + 1)
        )
        red_plane = f'["plane"] = {{ ["group"] = {{ {_lua_group(1, gid, "Bandit-1", "CAP", bx, py, b_pts, b_units)} }} }},'
    return _lua_mission_envelope(start_t, px, py, ", ".join(blue_groups), red_plane)
