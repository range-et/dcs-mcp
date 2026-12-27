def _exec_command(store: ChatStore, settings: Any, arguments: dict[str, Any], discovered: dict[str, tuple[str, str, str, str]], stop: threading.Event, user_text: str, chat: str, local: bool = False) -> tuple[str | None, dict[str, Any]]:
    _ = chat
    cid = arguments.get('command_id')
    more = arguments.get('more_steps', False)
    if not ({'command_id', 'value'} <= set(arguments) <= {'command_id', 'value', 'more_steps'}) or type(more) is not bool or not isinstance(cid, str) or cid not in discovered:
        raise ValueError('Discover the command in this turn before executing it.')
    aircraft, session, label, iface = discovered[cid]
    reason = check_command_semantics(user_text, label, iface, arguments['value'], aircraft) if label and user_text.strip() else ''
    stale = _settings_stale(store, settings)
    if reason == 'repeat_call_required':
        if stale:
            raise ValueError('Settings changed during interpretation. Repeat the request.')
        if not settings.commands_enabled:
            return 'Command not confirmed: Enable cockpit commands in Settings first. No automatic retry.', {}
        if getattr(settings, 'confirm_destructive', True):
            discovered.pop(cid, None)
            return evaluate_repeat_guard(user_text, label, arguments['value'])[1], {}
        reason = ''
    if reason:
        raise ValueError(reason)
    if stale:
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    try:
        out = dcs_tools.execute(settings, cid, arguments['value'], aircraft, session, stop, user_text=user_text)
    except ValueError as exc:
        if local:
            raise
        return f'Command not confirmed: {exc}. No automatic retry.', {}
    except (DcsctlError, OSError) as exc:
        if local and any(m in str(exc).lower() for m in ('momentary', 'numeric value', 'integer argument', 'text argument', 'outside the installed')):
            raise
        return f'Command not confirmed: {exc}. No automatic retry.', {}
    discovered.pop(cid, None)
    if more and not any(tok in out.lower() for tok in ('cancelled', 'confirmed=false', 'sent/unconfirmed', 'not confirmed', 'rejected')):
        return None, {'executed': out}
    return out, {}
