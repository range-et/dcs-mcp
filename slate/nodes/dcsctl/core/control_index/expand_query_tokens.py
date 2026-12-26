def expand_query_tokens(query: str) -> tuple[set[str], set[str]]:
    tokens = re.findall(r'[a-z0-9]+', query.lower())
    stop_words = {'the', 'a', 'an', 'and', 'or', 'my', 'for', 'to', 'in', 'on', 'of', 'is', 'what', 'whats', 'where', 'how', 'show', 'give', 'me', 'please', 'key', 'keys', 'keybind', 'keybinds', 'binding', 'bindings', 'command', 'commands', 'control', 'controls'}
    primary = [t for t in tokens if t not in stop_words]
    expanded = set(primary)
    for tok in primary:
        if len(tok) > 3 and tok.endswith('s'):
            expanded.add(tok[:-1])
    groups = (
        {'nav', 'navigation', 'position', 'exterior'},
        {'cat', 'catapult', 'launch', 'launchbar', 'salute', 'hook', 'strut', 'kneel'},
        {'startup', 'start', 'crank', 'apu', 'battery', 'power'},
        {'chaff', 'flare', 'cms', 'countermeasure', 'dispense'},
        {'airbrake', 'speedbrake', 'brake', 'spd', 'brk'},
        {'radar', 'wcs', 'awg', 'tid', 'ddd', 'lock', 'fcr', 'unlock'}
    )
    for group in groups:
        if expanded & group:
            expanded |= group
    return (set(primary), expanded)
