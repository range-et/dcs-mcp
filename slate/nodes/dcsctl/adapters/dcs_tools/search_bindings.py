def search_bindings(profile: Path, query: str = "", aircraft: str = "", only_bound: bool = False, limit: int = 25) -> dict[str, Any]:
    ctx = resolve_aircraft(profile, aircraft)
    entries = control_entries(profile, ctx['aircraft'])
    found = search_entries(entries, query, limit=limit, only_bound=only_bound)
    return {
        'aircraft': ctx['aircraft'],
        'session': ctx['session'],
        'live': ctx['live'],
        'total': len(entries),
        'matched': len(found),
        'controls': [e.model_dump(mode='json') for e in found]
    }
