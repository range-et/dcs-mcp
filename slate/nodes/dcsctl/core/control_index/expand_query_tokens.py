def expand_query_tokens(query: str) -> tuple[set[str], set[str]]:
    # Extract tokens matching r'[a-z0-9]+' from lowercased query
    tokens = re.findall(r'[a-z0-9]+', query.lower())

    # Define stop words to drop
    stop_words = {
        'the', 'a', 'an', 'and', 'or', 'my', 'for', 'to', 'in', 'on', 'of',
        'is', 'what', 'whats', 'where', 'how', 'show', 'give', 'me', 'please',
        'key', 'keys', 'keybind', 'keybinds', 'binding', 'bindings',
        'command', 'commands', 'control', 'controls'
    }

    # Primary tokens: tokens not in stop_words
    primary = [t for t in tokens if t not in stop_words]
    primary_set = set(primary)

    # Start expanded with primary
    expanded = set(primary_set)

    # Add singular forms for plural tokens (len > 3 and ends with 's')
    for tok in primary:
        if len(tok) > 3 and tok.endswith('s'):
            expanded.add(tok[:-1])

    # Define synonym groups
    groups = (
        {'nav', 'navigation', 'position', 'exterior'},
        {'cat', 'catapult', 'launch', 'launchbar', 'salute', 'hook', 'strut', 'kneel'},
        {'startup', 'start', 'crank', 'apu', 'battery', 'power'},
        {'chaff', 'flare', 'cms', 'countermeasure', 'dispense'},
        {'airbrake', 'speedbrake', 'brake'},
        {'radar', 'wcs', 'awg', 'tid', 'ddd', 'lock'}
    )

    # Expand with intersected groups
    for group in groups:
        if expanded & group:
            expanded |= group

    return (primary_set, expanded)
