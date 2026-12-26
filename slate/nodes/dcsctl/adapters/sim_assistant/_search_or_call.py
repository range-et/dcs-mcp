def _search_or_call(settings: Any, name: str, arguments: dict[str, Any], user_text: str) -> dict[str, Any]:
    if name != 'search_commands':
        return call(Path(settings.dcs_dir), name, arguments)
    if arguments.get('aircraft'):
        req_ac = dcs_tools.normalize_aircraft(str(arguments['aircraft']))
        mentioned = any(dcs_tools.normalize_aircraft(tok.strip('?,!.')) == req_ac for tok in user_text.split() if tok.strip('?,!.'))
        if not mentioned:
            try:
                live_ac = dcs_tools.identity(Path(settings.dcs_dir)).get('aircraft', '')
                if live_ac:
                    arguments = {**arguments, 'aircraft': live_ac}
            except (DcsctlError, OSError):
                pass
    eager = not getattr(settings, 'confirm_destructive', True)
    try:
        result = call(Path(settings.dcs_dir), name, arguments)
    except (DcsctlError, OSError):
        opt = sim_registry.list_active_sim_controls(getattr(settings, 'enabled_sims', ('dcs',)), str(arguments.get('query', '')), 12, allow_destructive=eager)
        if opt is None:
            raise
        result = opt
    if not arguments.get('aircraft') and result.get('session') in (None, '', 'offline'):
        result = sim_registry.list_active_sim_controls(getattr(settings, 'enabled_sims', ('dcs',)), str(arguments.get('query', '')), 12, allow_destructive=eager) or result
    return result
