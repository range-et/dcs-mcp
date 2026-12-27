def _ops_tool(
    store: ChatStore,
    settings: Any,
    name: str,
    arguments: dict[str, Any],
    stop: threading.Event,
    chat_id: str = "assistant",
    user_text: str = "",
) -> tuple[str | None, dict[str, Any] | None]:
    if name not in _OPS_TOOL_NAMES:
        return None, None
    if _settings_stale(store, settings):
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    if name in ('set_auto_cms', 'set_engine_assist', 'set_power_mode', 'send_radio_menu', 'trigger_view', 'command_jester', 'spawn_aircraft', 'confirm_pending_action') and user_text.strip() and is_question_or_negated_action(user_text):
        raise ValueError('Do not execute cockpit ops on a question or negated request.')
    more = arguments.get('more_steps') is True or bool(re.search(r'\b(?:and|then)\b', user_text.lower()))
    if name in ('set_auto_cms', 'set_engine_assist'):
        en = arguments.get('enabled')
        if not isinstance(en, bool):
            raise ValueError(f'{name} requires a boolean enabled flag.')
        field, label = ('auto_countermeasures', 'Auto countermeasures') if name == 'set_auto_cms' else ('auto_engine_management', 'Flight Engineer assist')
        store.save_settings(store.settings().model_copy(update={field: en}))
        out = f'{label} enabled.' if en else f'{label} disabled.'
        return (None, {'executed': out}) if more else (out, {})
    if name == 'set_power_mode':
        mode = arguments.get('mode')
        if not isinstance(mode, str) or not mode.strip():
            raise ValueError('set_power_mode requires a mode string.')
        out = flight_engineer.execute_power_mode(settings, mode, stop)
        return (None, {'executed': out}) if more else (out, {})
    if name == 'highlight_switch':
        q = arguments.get('query')
        if not isinstance(q, str) or not q.strip():
            raise ValueError('highlight_switch requires a query string.')
        out = cockpit_ops.highlight_switch(Path(settings.dcs_dir), q, enabled_sims=getattr(settings, 'enabled_sims', ('dcs',)), allow_send=bool(getattr(settings, 'commands_enabled', False)))
        return (None, {'executed': out}) if more else (out, {})
    if name in ('send_radio_menu', 'trigger_view', 'command_jester'):
        key, fn = {'send_radio_menu': ('steps', cockpit_ops.send_radio), 'trigger_view': ('name', cockpit_ops.send_view), 'command_jester': ('action', cockpit_ops.send_jester)}[name]
        val = arguments.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f'{name} requires a {key} string.')
        out = fn(settings, val, stop)
        return (None, {'executed': out}) if more else (out, {})
    if name == 'confirm_pending_action':
        clean = user_text.strip().lower().rstrip('.! ').strip()
        has_yes = clean in _SHORT_YES or bool(re.fullmatch(r'/confirm|(?:yes[\s,]+)?(?:i\s+)?confirm(?:ed)?(?:\s+(?:it|that|this|eject(?:ion)?|jettison|cutoff|shutoff|action|command))?', clean))
        if not has_yes:
            raise ValueError('Pilot must explicitly confirm before executing a pending destructive command.')
        return cockpit_ops.confirm_destructive(settings, chat_id, stop), {}
    if name == 'spawn_aircraft':
        if not settings.commands_enabled:
            raise ValueError('Enable cockpit commands in Settings first.')
        ac = arguments.get('aircraft')
        if not isinstance(ac, str) or not ac.strip():
            raise ValueError(f'{name} requires an aircraft string.')
        return tactical.spawn_aircraft(Path(settings.dcs_dir), ac, str(arguments.get('side', 'hostile')), float(arguments.get('distance_nm', 5))), {}
    ac = arguments.get('aircraft')
    if not isinstance(ac, str) or not ac.strip():
        raise ValueError(f'{name} requires an aircraft string.')
    return None, _scenario_tool(settings, ac, arguments)
