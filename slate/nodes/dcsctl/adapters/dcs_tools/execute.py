def execute(settings: ChatSettings, identifier: str, value: Any, aircraft: str, session: str, stop: threading.Event, *, user_text: str = "") -> str:
    if stop.is_set():
        raise InterruptedError('Command cancelled.')
    if not settings.commands_enabled:
        raise InvalidInputError('Enable cockpit commands in Settings first.')
    profile = Path(settings.dcs_dir)
    state = identity(profile)
    if (state['aircraft'], state['session']) != (aircraft, session):
        raise InvalidInputError('Aircraft/session changed. Start the command again.')
    matches = [t for t in commands(profile, aircraft) if command_id(t) == identifier]
    if len(matches) != 1:
        raise InvalidInputError('Command changed or is no longer installed. Browse again.')
    tool = matches[0]
    if user_text.strip():
        err = check_command_semantics(user_text, tool.label, tool.interface, value)
        if err:
            raise InvalidInputError(err)
    if isinstance(value, str) and value.strip().endswith('%') and tool.source == 'axis' and 'throttle' in tool.label.lower():
        value = throttle_percent_to_axis(float(value.strip()[:-1]))
    gear = gear_state(tool)
    if gear:
        if value is not None or not settings.gear_enabled:
            raise InvalidInputError('Gear arguments or execution permission are invalid.')
        result = set_gear(profile, gear, True, stop, expected_session=session, aircraft=aircraft)
        return f"Gear {gear}: {result['reason']}; confirmed={result['confirmed']}."
    action = tool.proposal({'value': value} if tool.value_schema else {})
    if not tool.value_schema and value is not None:
        raise InvalidInputError('This command takes no value.')
    out = catalog_tools.execute(profile, aircraft, action, stop, session)
    key = ' '.join(tool.label.lower().split()).removeprefix('toggle ').removeprefix('cycle ')
    binds = load_keybind_map(profile, aircraft).get(key)
    return f"{out} [Keybind: {', '.join(binds)}]" if binds else out
