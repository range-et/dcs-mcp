def expand_query_tokens(query: str) -> tuple[set[str], set[str]]:
    q_norm = re.sub(r'\bfox[\s-]*([123])\b', r'fox\1', query.lower())
    tokens = re.findall(r'[a-z0-9]+', q_norm)
    stop_words = {'the', 'a', 'an', 'and', 'or', 'my', 'for', 'to', 'in', 'on', 'of', 'is', 'what', 'whats', 'where', 'how', 'show', 'give', 'me', 'please', 'key', 'keys', 'keybind', 'keybinds', 'binding', 'bindings', 'command', 'commands', 'control', 'controls'}
    primary = [t for t in tokens if t not in stop_words]
    seed = set(primary)
    for tok in primary:
        if len(tok) > 3 and tok.endswith('s'):
            seed.add(tok[:-1])
    if 'brake' in seed and 'lock' in seed:
        primary = ['break' if t == 'brake' else t for t in primary]
        seed.discard('brake')
        seed.add('break')
    expanded = set(seed)
    groups = (
        {'nav', 'navigation', 'position', 'pos', 'exterior', 'outside', 'external'},
        {'salute', 'shooter'},
        {'cat', 'catapult', 'launch', 'launchbar', 'launchpad', 'hook', 'strut', 'kneel'},
        {'unfold', 'spread', 'fold', 'folding'},
        {'hook', 'tailhook', 'arrestor', 'arrester', 'bypass'},
        {'landing', 'taxi', 'strobe', 'anticollision', 'beacon', 'flood', 'console', 'nvg', 'night'},
        {'startup', 'start', 'crank', 'apu', 'battery', 'power', 'pwr'},
        {'chaff', 'flare', 'cms', 'countermeasure', 'dispense'},
        {'airbrake', 'speedbrake', 'brake', 'spd', 'brk', 'board', 'boards', 'drag', 'slow'},
        {'master', 'arm', 'hot', 'safe'},
        {'radar', 'wcs', 'awg', 'tid', 'ddd', 'lock', 'fcr', 'tdc', 'designator', 'tms', 'depress'},
        {'unlock', 'deselect', 'break', 'clear', 'cancel'},
        {'gun', 'guns', 'cannon', 'dogfight', 'bfm', 'bore', 'vertical', 'hmcs', 'hmd', 'helmet'},
        {'bvr', 'tws', 'rws', 'stt', 'amraam', 'sparrow', 'phoenix'},
        {'fox', 'fox1', 'fox2', 'fox3', 'rifle', 'magnum', 'bruiser', 'pickle', 'wpn', 'weapon', 'store', 'fire', 'shoot', 'trigger'},
        {'fox2', 'sidewinder', 'aim', '9', 'aim9', 'heater'},
        {'fox3', 'amraam', 'aim', '120', 'aim120', 'phoenix', 'aim54'},
        {'fox1', 'sparrow', 'aim', '7', 'aim7'}
    )
    for group in groups:
        if seed & group:
            expanded |= group
    return (set(primary), expanded)
