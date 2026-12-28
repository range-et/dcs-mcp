def execute(
    settings: ChatSettings,
    identifier: str,
    value: Any,
    aircraft: str,
    session: str,
    stop: threading.Event,
    *,
    user_text: str = "",
) -> str:
    if stop.is_set():
        raise InterruptedError('Command cancelled.')
    if not settings.commands_enabled:
        raise InvalidInputError('Enable cockpit commands in Settings first.')
    eager = not getattr(settings, 'confirm_destructive', True)
    if identifier.startswith('sim:'):
        return sim_registry.execute_sim_control(
            identifier, settings.enabled_sims,
            aircraft=aircraft, session=session,
            user_text=user_text, allow_destructive=eager
        )
    profile = Path(settings.dcs_dir)
    state = identity(profile)
    if (state['aircraft'], state['session']) != (aircraft, session):
        raise InvalidInputError('Aircraft/session changed. Start the command again.')
    matches = [t for t in commands(profile, aircraft) if command_id(t) == identifier]
    if len(matches) != 1:
        raise InvalidInputError('Command changed or is no longer installed. Browse again.')
    tool = matches[0]
    if not tool.value_schema:
        value = None
    if user_text.strip():
        err = check_command_semantics(user_text, tool.label, tool.interface, value, aircraft)
        if err == 'repeat_call_required':
            if not eager:
                raise InvalidInputError(evaluate_repeat_guard(user_text, tool.label, value)[1])
        elif err:
            raise InvalidInputError(err)
    elif not eager:
        g_st, g_msg = evaluate_repeat_guard('', tool.label, value)
        if g_st == 'repeat_required':
            raise InvalidInputError(g_msg)
    if isinstance(value, str) and value.strip().endswith('%') and tool.source == 'axis' and 'throttle' in tool.label.lower():
        value = throttle_percent_to_axis(float(value.strip()[:-1]))
    gear = gear_state(tool)
    if gear:
        if value is not None or not settings.gear_enabled:
            raise InvalidInputError('Gear arguments or execution permission are invalid.')
        result = set_gear(profile, gear, True, stop, expected_session=session, aircraft=aircraft)
        return f"Gear {gear}: {result['reason']}; confirmed={result['confirmed']}"
    action = tool.proposal({'value': value} if tool.value_schema else {})
    out = catalog_tools.execute(profile, aircraft, action, stop, session)
    if tool.source != 'axis':
        highlight.auto_box_control(profile, aircraft, tool.label)
    key = ' '.join(tool.label.lower().split()).removeprefix('toggle ').removeprefix('cycle ')
    binds = load_keybind_map(profile, aircraft).get(key)
    return f"{out} [Keybind: {', '.join(binds)}]" if binds else out
