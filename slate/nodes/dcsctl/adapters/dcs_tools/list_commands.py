def list_commands(profile: Path, query: str = "", offset: int = 0, aircraft: str = "") -> dict[str, Any]:
    if not 0 <= offset <= 20000:
        raise InvalidInputError('Invalid catalogue offset.')

    if aircraft.strip():
        ctx = resolve_aircraft(profile, aircraft)
        ac, sess = ctx['aircraft'], ctx['session']
    else:
        state = identity(profile)
        ac, sess = state['aircraft'], state['session']

    all_tools = commands(profile, ac)
    keymap = load_keybind_map(profile, ac)

    selected = [t for t in all_tools if matches(t.label + ' ' + t.category, query)]

    if not selected and query.strip():
        p, exp = expand_query_tokens(query)
        selected = [t for t in all_tools if any(w.startswith(tok) for tok in exp for w in words(t.label + ' ' + t.category))]

    items = [
        describe(t, keymap.get(' '.join(t.label.lower().split())) or
                 keymap.get(' '.join(t.label.lower().split()).removeprefix('toggle ').removeprefix('cycle ')) or ())
        for t in selected
    ]

    return {'aircraft': ac, 'session': sess, 'total': len(selected), 'offset': offset, 'commands': items[offset : offset + 30]}
