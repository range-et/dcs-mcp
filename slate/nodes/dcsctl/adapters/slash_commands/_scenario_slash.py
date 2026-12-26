def _scenario_slash(profile: Path, tail: str) -> str:
    tokens = tail.split()
    if not tokens:
        return 'Usage: /scenario <aircraft|random> [options...]'
    if tokens[0].lower() == 'random':
        if len(tokens) < 2:
            return 'Usage: /scenario random <aircraft> [situation] [seed]'
        ac = tokens[1]
        sit = tokens[2] if len(tokens) >= 3 and not tokens[2].isdigit() else 'random'
        st = tokens[3] if len(tokens) >= 4 else (tokens[2] if len(tokens) >= 3 and tokens[2].isdigit() else '')
        seed = int(st) if st.isdigit() else 42
        res = cockpit_ops.build_scenario(profile, ac, situation=sit, seed=seed)
        return f"Random scenario ready: {res['path']} ({res['aircraft']}, {res.get('situation', '')}, {res.get('weather', 'clear')}, {res['time_of_day']})."
    aircraft, start_mode, tod, airfield, weather, use_carrier, bandit = tokens[0], 'cold', 'sunset', 'vaziani', 'clear', False, ''
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx].lower()
        if tok == 'vs':
            if idx + 1 >= len(tokens):
                return "Missing bandit aircraft after 'vs'."
            bandit = tokens[idx + 1]
            idx += 2
            continue
        if tok in ('cold', 'hot', 'runway', 'airborne', 'approach'):
            start_mode = tok
        elif tok in ('dawn', 'morning', 'noon', 'sunset', 'dusk', 'night'):
            tod = tok
        elif tok in ('vaziani', 'batumi', 'kobuleti'):
            airfield = tok
        elif tok in ('clear', 'scattered', 'overcast', 'storm', 'windy', 'fog'):
            weather = tok
        elif tok == 'carrier':
            use_carrier = True
        else:
            return f"Unknown /scenario option '{tokens[idx]}'."
        idx += 1
    res = cockpit_ops.build_scenario(profile, aircraft, airfield=airfield, start_mode=start_mode, time_of_day=tod, bandit_aircraft=bandit, weather=weather, use_carrier=use_carrier)
    return f"Scenario ready: {res['path']} ({res['aircraft']}, {res['airfield']}, {res['start_mode']}, {res['time_of_day']})."
