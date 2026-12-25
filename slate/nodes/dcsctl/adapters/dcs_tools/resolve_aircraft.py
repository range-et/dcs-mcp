def resolve_aircraft(profile: Path, aircraft: str = "") -> dict[str, Any]:
    target = normalize_aircraft(aircraft)
    try:
        state = identity(profile)
        if state.get('aircraft') and (not target or state['aircraft'] == target):
            return {'aircraft': state['aircraft'], 'session': state['session'], 'live': True}
    except (DcsctlError, OSError):
        pass

    if target:
        return {'aircraft': target, 'session': 'offline', 'live': False}

    try:
        last = bridge_status(profile).get('aircraft', '').strip()
        if last:
            return {'aircraft': last, 'session': 'offline', 'live': False}
    except (DcsctlError, OSError):
        pass

    cached = sorted((profile / 'dcsctl').glob('catalog-*.tsv')) if (profile / 'dcsctl').is_dir() else []
    if cached:
        return {'aircraft': cached[0].stem.removeprefix('catalog-'), 'session': 'offline', 'live': False}

    raise InvalidInputError('Specify an aircraft (e.g. F-14B, F-15C, P-51D) or enter a cockpit first.')
