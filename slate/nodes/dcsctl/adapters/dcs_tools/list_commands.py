def list_commands(profile: Path, query: str = '', offset: int = 0, aircraft: str = '') -> dict[str, Any]:
    if not (0 <= offset <= 20000):
        raise InvalidInputError('Invalid catalogue offset.')
    if aircraft.strip():
        ctx = resolve_aircraft(profile, aircraft)
        ac, sess = ctx['aircraft'], ctx['session']
    else:
        state = identity(profile)
        ac, sess = state['aircraft'], state['session']
    all_tools = commands(profile, ac)
    keymap = load_keybind_map(profile, ac)
    selected = rank_commands(list(all_tools), query) if query.strip() else list(all_tools)
    items = []
    for t in selected:
        label = ' '.join(t.label.lower().split())
        bindings = keymap.get(label) or keymap.get(label.removeprefix('toggle ').removeprefix('cycle ')) or ()
        items.append(describe(t, bindings))
    return {'aircraft': ac, 'session': sess, 'total': len(selected), 'offset': offset, 'commands': items[offset : offset + 30]}
