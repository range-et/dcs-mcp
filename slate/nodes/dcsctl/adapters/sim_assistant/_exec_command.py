def _exec_command(store: ChatStore, settings: Any, arguments: dict[str, Any], discovered: dict[str, tuple[str, str, str, str]], stop: threading.Event, user_text: str, chat: str) -> tuple[str | None, dict[str, Any]]:
    cid = arguments.get('command_id')
    more = arguments.get('more_steps', False)
    if not ({'command_id', 'value'} <= set(arguments) <= {'command_id', 'value', 'more_steps'}) or type(more) is not bool or not isinstance(cid, str) or cid not in discovered:
        raise ValueError('Discover the command in this turn before executing it.')
    aircraft, session, label, iface = discovered.pop(cid)
    reason = check_command_semantics(user_text, label, iface, arguments['value']) if label and user_text.strip() else ''
    stale = store.settings().model_copy(update={'auto_countermeasures': settings.auto_countermeasures, 'auto_engine_management': settings.auto_engine_management}) != settings
    if reason == 'destructive_command_blocked':
        if stale:
            raise ValueError('Settings changed during interpretation. Repeat the request.')
        if not settings.commands_enabled:
            return 'Command not confirmed: Enable cockpit commands in Settings first. No automatic retry.', {}
        if getattr(settings, 'confirm_destructive', True):
            return cockpit_ops.stage_destructive(chat, cid, aircraft, session, label, arguments['value']), {}
        reason = ''
    if reason:
        raise ValueError(reason)
    if stale:
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    try:
        out = dcs_tools.execute(settings, cid, arguments['value'], aircraft, session, stop)
    except (DcsctlError, OSError, ValueError) as exc:
        return f'Command not confirmed: {exc}. No automatic retry.', {}
    if more:
        return None, {'executed': out}
    return out, {}
