def _search_or_call(settings: Any, name: str, arguments: dict[str, Any], user_text: str) -> dict[str, Any]:
    enabled: Any = tuple(getattr(settings, 'enabled_sims', ('dcs',)))
    if name != 'search_commands':
        if name in ('get_vector', 'browse_command_tree', 'tactical_picture'):
            return call(Path(settings.dcs_dir), name, arguments, enabled_sims=enabled)
        return call(Path(settings.dcs_dir), name, arguments)
    dcs_on = 'dcs' in enabled
    req_ac = ''
    mentioned = False
    if arguments.get('aircraft'):
        req_ac = dcs_tools.normalize_aircraft(str(arguments['aircraft']))
        mentioned = any(dcs_tools.normalize_aircraft(tok.strip('?,!.')) == req_ac
                        for tok in user_text.split() if tok.strip('?,!.'))
        if not mentioned and dcs_on:
            try:
                live_ac = dcs_tools.identity(Path(settings.dcs_dir)).get('aircraft', '')
                if live_ac:
                    arguments = {**arguments, 'aircraft': live_ac}
            except (DcsctlError, OSError):
                pass
    allow_g = (not getattr(settings, 'confirm_destructive', True)) or (evaluate_repeat_guard(user_text)[0] == 'satisfied')
    q = str(arguments.get('query', ''))
    if not dcs_on:
        opt = sim_registry.list_active_sim_controls(enabled, q, 12, allow_destructive=allow_g)
        if opt is None or (mentioned and dcs_tools.normalize_aircraft(str(opt.get('aircraft', ''))) != req_ac):
            raise InvalidInputError('No active simulator session matches the requested controls.')
        return opt
    try:
        result = call(Path(settings.dcs_dir), name, arguments)
    except (DcsctlError, OSError):
        opt = sim_registry.list_active_sim_controls(enabled, q, 12, allow_destructive=allow_g)
        if opt is None or (mentioned and dcs_tools.normalize_aircraft(str(opt.get('aircraft', ''))) != req_ac):
            raise
        result = opt
    if result.get('session') in (None, '', 'offline'):
        opt = sim_registry.list_active_sim_controls(enabled, q, 12, allow_destructive=allow_g)
        if opt is not None and (not mentioned or dcs_tools.normalize_aircraft(str(opt.get('aircraft', ''))) == req_ac):
            result = opt
    return result
