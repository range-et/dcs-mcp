def control_entries(profile: Path, aircraft: str) -> tuple[ControlEntry, ...]:
    keymap = load_keybind_map(profile, aircraft)
    tools = commands(profile, aircraft)
    canon_map = {' '.join(k.lower().split('(')[0].replace(',', ' ').replace('-', ' ').split()): v for k, v in keymap.items()}
    seen_names: set[str] = set()
    entries: list[ControlEntry] = []
    for t in tools:
        raw = ' '.join(t.label.lower().split())
        alt = raw.removeprefix('toggle ').removeprefix('cycle ').removeprefix('press ')
        c1 = ' '.join(alt.split('(')[0].replace(',', ' ').replace('-', ' ').split())
        c2 = c1.removeprefix('stick ').removeprefix('throttle ').removeprefix('pilot ')
        binds = keymap.get(raw) or keymap.get(alt) or canon_map.get(c1) or canon_map.get(c2) or ()
        seen_names.update({raw, alt})
        hint = t.value_schema if t.value_schema else 'toggle/press'
        unavail = '' if gear_state(t) else t.unavailable
        entries.append(ControlEntry(
            control_id=command_id(t), aircraft=aircraft, source=t.source,
            identifier=t.identifier, interface=t.interface, label=t.label,
            category=t.category, bindings=binds, value_hint=hint, unavailable=unavail
        ))
    for name, binds in sorted(keymap.items()):
        if name not in seen_names:
            entries.append(ControlEntry(
                control_id='keybind:' + name.replace(' ', '_')[:40], aircraft=aircraft,
                source='binding', identifier=name.replace(' ', '_')[:60], interface='keybind',
                label=name.title(), category='Keybind', bindings=binds,
                value_hint='physical keybind', unavailable='keybind reference'
            ))
    return tuple(entries)
