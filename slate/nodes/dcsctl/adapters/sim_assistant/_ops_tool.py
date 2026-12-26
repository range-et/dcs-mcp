def _ops_tool(
    store: ChatStore,
    settings: Any,
    name: str,
    arguments: dict[str, Any],
    stop: threading.Event,
    chat_id: str = "assistant",
    user_text: str = "",
) -> tuple[str | None, dict[str, Any] | None]:
    if name not in ('send_radio_menu', 'trigger_view', 'command_jester', 'confirm_pending_action', 'build_scenario', 'spawn_aircraft'):
        return None, None
    if store.settings() != settings:
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    if name == 'send_radio_menu':
        steps = arguments.get('steps')
        if not isinstance(steps, str) or not steps.strip():
            raise ValueError('send_radio_menu requires a steps string.')
        return cockpit_ops.send_radio(settings, steps, stop), {}
    if name == 'trigger_view':
        vname = arguments.get('name')
        if not isinstance(vname, str) or not vname.strip():
            raise ValueError('trigger_view requires a view name string.')
        return cockpit_ops.send_view(settings, vname, stop), {}
    if name == 'command_jester':
        action = arguments.get('action')
        if not isinstance(action, str) or not action.strip():
            raise ValueError('command_jester requires an action string.')
        return cockpit_ops.send_jester(settings, action, stop), {}
    if name == 'confirm_pending_action':
        low = user_text.strip().lower()
        clean = low.rstrip('.! ').strip()
        short_yes = clean in _SHORT_YES
        has_yes = short_yes or bool(re.search(r'^/confirm\b|\bconfirm(?:ed)?\b', low))
        has_no = low.endswith('?') or bool(re.search(r'\b(?:no|not|dont|cancel|abort|stop|wait|never)\b|don\'t', low))
        if not has_yes or has_no:
            raise ValueError('Pilot must explicitly confirm before executing a pending destructive command.')
        return cockpit_ops.confirm_destructive(settings, chat_id, stop), {}
    ac = arguments.get('aircraft')
    if not isinstance(ac, str) or not ac.strip():
        raise ValueError(f'{name} requires an aircraft string.')
    if name == 'spawn_aircraft':
        if not settings.commands_enabled:
            raise ValueError('Enable cockpit commands in Settings first.')
        return tactical.spawn_aircraft(Path(settings.dcs_dir), ac, str(arguments.get('side', 'hostile')), float(arguments.get('distance_nm', 5))), {}
    dcs_dir = str(settings.dcs_dir).strip()
    if not dcs_dir:
        raise ValueError('Configure the DCS profile in Settings first.')
    res = cockpit_ops.build_scenario(
        Path(dcs_dir), ac,
        airfield=str(arguments.get('airfield', 'vaziani')),
        start_mode=str(arguments.get('start_mode', 'cold')),
        time_of_day=str(arguments.get('time_of_day', 'sunset')),
        bandit_aircraft=str(arguments.get('bandit_aircraft', '')),
        bandit_count=int(arguments.get('bandit_count', 1)),
        include_awacs=bool(arguments.get('include_awacs', True)),
        include_tanker=bool(arguments.get('include_tanker', False)),
    )
    return None, res
