def _step_tool(
    store: ChatStore,
    settings: Any,
    item: dict[str, Any],
    key: str,
    local: bool,
    discovered: dict[str, tuple[str, str, str, str]],
    stop: threading.Event,
    user_text: str = "",
    observed_live: bool = False,
    chat: str = "assistant",
    acted: bool = False,
) -> tuple[str | None, bool, dict[str, Any]]:
    try:
        arguments = json.loads(item['function']['arguments'])
        if not isinstance(arguments, dict):
            raise ValueError('Tool arguments must be an object.')
        name = item['function']['name']
        if name == 'answer':
            msg = arguments.get('message')
            if not isinstance(msg, str) or not msg.strip():
                raise ValueError('Answer requires a nonempty message.')
            ungrounded = answer_grounding_flow(user_text, msg, observed_live, acted)
            return (ungrounded or msg[:8000]), local, {}
        if name == 'escalate':
            if local and key:
                return None, False, {'status': 'escalated to cloud; preserve the original request'}
            suffix = 'OpenRouter escalation needs a saved key.' if not key else ''
            return f'Please choose the intended control with /commands or /<control>. {suffix}', local, {}
        wt_msg, wt_res = _ops_tool(store, settings, name, arguments, stop, chat, user_text)
        if wt_msg is not None or wt_res is not None:
            return wt_msg, local, (wt_res or {})
        if name == 'execute_command':
            ex_msg, ex_res = _exec_command(store, settings, arguments, discovered, stop, user_text, chat, local)
            return ex_msg, local, ex_res
        result = _search_or_call(settings, name, arguments, user_text)
        for row in result.get('commands', result.get('controls', [])):
            row_id = row.get('id') or row.get('control_id')
            if isinstance(row_id, str) and not row.get('unavailable') and result.get('session') not in (None, '', 'offline'):
                discovered[row_id] = (result['aircraft'], result['session'], str(row.get('label', '')), str(row.get('interface', '')))
        return None, local, result
    except (DcsctlError, OSError, ValueError, KeyError, TypeError) as exc:
        next_local = False if (local and key) else local
        return None, next_local, {'unavailable': str(exc)}
