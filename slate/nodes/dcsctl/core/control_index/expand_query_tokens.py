def expand_query_tokens(query: str) -> tuple[set[str], set[str]]:
    tokens = re.findall(r'[a-z0-9]+', query.lower())
    stop_words = {'the', 'a', 'an', 'and', 'or', 'my', 'for', 'to', 'in', 'on', 'of', 'is', 'what', 'whats', 'where', 'how', 'show', 'give', 'me', 'please', 'key', 'keys', 'keybind', 'keybinds', 'binding', 'bindings', 'command', 'commands', 'control', 'controls'}
    primary = [t for t in tokens if t not in stop_words]
    seed = set(primary)
    for tok in primary:
        if len(tok) > 3 and tok.endswith('s'):
            seed.add(tok[:-1])
    expanded = set(seed)
    groups = [
        {'nav', 'navigation', 'position', 'exterior', 'outside', 'external'},
        {'cat', 'catapult', 'launch', 'launchbar', 'salute', 'hook', 'strut', 'kneel'},
        {'hook', 'tailhook', 'arrestor', 'arrester', 'bypass'},
        {'landing', 'taxi', 'strobe', 'anticollision', 'beacon', 'flood', 'console', 'nvg', 'night'},
        {'startup', 'start', 'crank', 'apu', 'battery', 'power'},
        {'chaff', 'flare', 'cms', 'countermeasure', 'dispense'},
        {'airbrake', 'speedbrake', 'brake', 'spd', 'brk', 'board', 'boards', 'drag', 'slow'},
        {'master', 'arm', 'hot', 'safe'},
        {'radar', 'wcs', 'awg', 'tid', 'ddd', 'lock', 'fcr', 'unlock'},
        {'unlock', 'deselect', 'break', 'clear'},
        {'gun', 'guns', 'cannon', 'dogfight', 'bfm', 'bore', 'vertical', 'hmcs', 'hmd', 'helmet'},
        {'bvr', 'tws', 'rws', 'stt', 'amraam', 'sparrow', 'phoenix'}
    ]
    for group in groups:
        if seed & group:
            expanded |= group
    return (set(primary), expanded)
