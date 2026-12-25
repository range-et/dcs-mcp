def _ops_slash(  # noqa: PLR0913, PLR0917
    store: ChatStore,
    profile: Path,
    chat: str,
    head: str,
    tail: str,
    stop: threading.Event,
) -> str | None:
    if head == 'radio':
        if not tail:
            return 'Usage: /radio <steps or preset> (e.g. /radio atc,1,1 or /radio open,f10,f2)'
        return cockpit_ops.send_radio(store.settings(), tail, stop)
    if head == 'view':
        if not tail:
            return 'Usage: /view <cockpit|external|flyby|chase|map|kneeboard|active_pause|...>'
        return cockpit_ops.send_view(store.settings(), tail, stop)
    if head == 'jester':
        if not tail:
            return 'Usage: /jester <break_lock|tid_100|wcs_tws|silent|talk|iceman_hold|...>'
        return cockpit_ops.send_jester(store.settings(), tail, stop)
    if head == 'awacs':
        mode = tail.split(maxsplit=1)[0] if tail.strip() else 'bogey_dope'
        return str(cockpit_ops.awacs_call(profile, mode)['summary'])
    if head == 'confirm':
        return cockpit_ops.confirm_destructive(store.settings(), chat, stop)
    if head == 'scenario':
        tokens = tail.split()
        if not tokens:
            return 'Usage: /scenario <aircraft> [cold|hot|runway|airborne] [dawn|morning|noon|sunset|night] [vaziani|batumi|kobuleti] [vs <bandit>]'
        aircraft = tokens[0]
        start_mode = 'cold'
        tod = 'sunset'
        airfield = 'vaziani'
        bandit = ''
        idx = 1
        while idx < len(tokens):
            tok = tokens[idx].lower()
            if tok == 'vs':
                if idx + 1 >= len(tokens):
                    return "Missing bandit aircraft after 'vs'. Usage: /scenario <aircraft> [cold|hot|runway|airborne] [dawn|morning|noon|sunset|night] [vaziani|batumi|kobuleti] [vs <bandit>]"
                bandit = tokens[idx + 1]
                idx += 2
                continue
            if tok in ('cold', 'hot', 'runway', 'airborne'):
                start_mode = tok
            elif tok in ('dawn', 'morning', 'noon', 'sunset', 'night'):
                tod = tok
            elif tok in ('vaziani', 'batumi', 'kobuleti'):
                airfield = tok
            else:
                return f"Unknown /scenario option '{tokens[idx]}'. Valid options: cold|hot|runway|airborne, dawn|morning|noon|sunset|night, vaziani|batumi|kobuleti, vs <bandit>."
            idx += 1
        res = cockpit_ops.build_scenario(profile, aircraft, airfield=airfield, start_mode=start_mode, time_of_day=tod, bandit_aircraft=bandit)
        return f"Scenario ready: {res['path']} ({res['aircraft']}, {res['airfield']}, {res['start_mode']}, {res['time_of_day']})."
    return None
