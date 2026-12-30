def _exec_command(
    store: ChatStore,
    settings: Any,
    arguments: dict[str, Any],
    discovered: dict[str, tuple[str, str, str, str]],
    stop: threading.Event,
    user_text: str,
    chat: str,
    local: bool = False,
) -> tuple[str | None, dict[str, Any]]:
    _ = chat
    cid = arguments.get('command_id')
    val = arguments.get('value')
    more = arguments.get('more_steps', False)
    if not ({'command_id'} <= set(arguments) <= {'command_id', 'value', 'more_steps'}):
        raise ValueError('Invalid execute_command keys; pass command_id and optional value/more_steps.')
    if type(more) is not bool:
        raise ValueError('more_steps must be a boolean.')
    if not isinstance(cid, str) or not cid.strip():
        raise ValueError('Discover the command in this turn before executing it.')
    if cid not in discovered:
        target = cid.strip().lower()
        matches = [k for k, v in discovered.items() if v[2].strip().lower() == target]
        if len(matches) == 1:
            cid = matches[0]
        else:
            ids = ', '.join(list(discovered)[:6]) or 'none'
            raise ValueError(f'Unknown command_id {cid!r}; discover the command in this turn (available: {ids}).')
    aircraft, session, label, _iface = discovered[cid]
    stale = _settings_stale(store, settings)
    ctrl_guard, ctrl_cue = evaluate_repeat_guard('', label, val) if label else ('none', '')
    if ctrl_guard == 'repeat_required' and getattr(settings, 'confirm_destructive', True):
        if stale:
            raise ValueError('Settings changed during interpretation. Repeat the request.')
        if not settings.commands_enabled:
            return 'Command not confirmed: Enable cockpit commands in Settings first. No automatic retry.', {}
        u_guard, u_cue = evaluate_repeat_guard(user_text, label, val) if user_text.strip() else ('repeat_required', ctrl_cue)
        if u_guard != 'satisfied':
            discovered.pop(cid, None)
            return (u_cue if u_guard == 'repeat_required' else ctrl_cue), {}
    if stale:
        raise ValueError('Settings changed during interpretation. Repeat the request.')
    try:
        out = dcs_tools.execute(settings, cid, val, aircraft, session, stop, user_text=user_text)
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
