def highlight_switch(
    profile: Path,
    query: str,
    aircraft: str = "",
    enabled_sims: tuple[SimId, ...] = ("dcs",),
    allow_send: bool = True,
) -> str:
    cleaned = query.strip()
    if not cleaned:
        raise InvalidInputError('Specify which switch or control to highlight.')
    if aircraft:
        state = dcs_runtime.fresh_bridge_status(profile, 3.0) or {}
        ac = aircraft
    else:
        try:
            state = dcs_tools.identity(profile)
            ac = state['aircraft']
        except DcsctlError:
            sims: tuple[SimId, ...] = tuple(s for s in enabled_sims if s != 'dcs')
            opt = sim_registry.list_active_sim_controls(sims, cleaned, 3) if sims else None
            if opt is None:
                raise
            cmds = opt.get('commands', [])
            shown = '; '.join(f"{c['label']}: {', '.join(c.get('bindings') or ['Unbound'])}" for c in cmds)
            msg = f"{opt['aircraft']} has no clickable 3D switches; controls: {shown}." if cmds else f"{opt['aircraft']} has no clickable 3D switches. No 3D switch or binding match for {cleaned!r}."
            return msg
    try:
        install_root = Path(dcs_runtime.find_install().path)
    except (DcsctlError, OSError):
        install_root = profile
    switches = highlight.load_aircraft_clickable(install_root, ac, profile)
    matches = find_clickable_switch(switches, cleaned, limit=1) if switches else ()
    if matches:
        sw = matches[0]
        ctrls = dcs_tools.search_bindings(profile, sw.hint, ac, limit=1).get('controls', [])
        binds = ', '.join(ctrls[0].get('bindings') or []) if ctrls else ''
        note = f' [Keybind: {binds}]' if binds else ''
        if state.get('multiplayer') == 'true':
            msg = f'{sw.hint} ({sw.element_name}){note} (3D highlight disabled in multiplayer).'
            return msg
        elif not allow_send:
            msg = f'{sw.hint} ({sw.element_name}){note} (enable cockpit commands in Settings to box it in 3D).'
            return msg
        else:
            highlight.send_highlight(profile, 1, sw.element_name)
            msg = f'Boxed {sw.hint} ({sw.element_name}) in your 3D cockpit{note}. Flip it directly or use /unhighlight to clear.'
            return msg
    ctrls = dcs_tools.search_bindings(profile, cleaned, ac, limit=3).get('controls', [])
    if ctrls:
        shown = '; '.join(f"{c['label']}: {', '.join(c.get('bindings') or ['Unbound'])}" for c in ctrls)
        prefix = f'{ac} has no clickable 3D switches; ' if not switches else f'No 3D switch match for {cleaned!r} in {ac}; '
        msg = f'{prefix}controls: {shown}.'
    else:
        msg = f'{ac} has no clickable 3D switches. No 3D switch or binding match for {cleaned!r}.' if not switches else f'No 3D switch match for {cleaned!r} in {ac}.'
    return msg
