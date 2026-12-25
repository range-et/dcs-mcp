def _step_tool(store: ChatStore, settings: Any, item: dict[str, Any], key: str, local: bool, discovered: dict[str, tuple[str, str, str, str]], stop: threading.Event, user_text: str = "", observed_live: bool = False, chat: str = "assistant") -> tuple[str | None, bool, dict[str, Any]]:
    try:
        arguments = json.loads(item['function']['arguments'])
        if not isinstance(arguments, dict):
            raise ValueError('Tool arguments must be an object.')
        name = item['function']['name']
        if name == 'answer':
            msg = arguments.get('message')
            if not isinstance(msg, str) or not msg.strip():
                raise ValueError('Answer requires a nonempty message.')
            ungrounded = check_live_state_grounding(user_text, msg, observed_live) or check_action_grounding(user_text, msg, False)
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
            cid = arguments.get('command_id')
            if set(arguments) != {'command_id', 'value'} or not isinstance(cid, str) or cid not in discovered:
                raise ValueError('Discover the command in this turn before executing it.')
            aircraft, session, label, iface = discovered.pop(cid)
            reason = check_command_semantics(user_text, label, iface, arguments['value']) if label and user_text.strip() else ''
            if reason == 'destructive_command_blocked':
                if store.settings() != settings:
                    raise ValueError('Settings changed during interpretation. Repeat the request.')
                if not settings.commands_enabled:
                    return 'Command not confirmed: Enable cockpit commands in Settings first. No automatic retry.', local, {}
                return cockpit_ops.stage_destructive(chat, cid, aircraft, session, label, arguments['value']), local, {}
            if reason:
                raise ValueError(reason)
            if store.settings() != settings:
                raise ValueError('Settings changed during interpretation. Repeat the request.')
            try:
                return dcs_tools.execute(settings, cid, arguments['value'], aircraft, session, stop), local, {}
            except (DcsctlError, OSError, ValueError) as exc:
                return f'Command not confirmed: {exc}. No automatic retry.', local, {}
        if name == 'search_commands' and arguments.get('aircraft'):
            req_ac = dcs_tools.normalize_aircraft(str(arguments['aircraft']))
            mentioned = any(dcs_tools.normalize_aircraft(tok.strip('?,!.')) == req_ac for tok in user_text.split() if tok.strip('?,!.'))
            if not mentioned:
                try:
                    live_ac = dcs_tools.identity(Path(settings.dcs_dir)).get('aircraft', '')
                    if live_ac:
                        arguments = {**arguments, 'aircraft': live_ac}
                except (DcsctlError, OSError):
                    pass
        result = call(Path(settings.dcs_dir), name, arguments)
        for row in result.get('commands', result.get('controls', [])):
            row_id = row.get('id') or row.get('control_id')
            if isinstance(row_id, str) and not row.get('unavailable') and result.get('session') not in (None, '', 'offline'):
                discovered[row_id] = (result['aircraft'], result['session'], str(row.get('label', '')), str(row.get('interface', '')))
        return None, local, result
    except (DcsctlError, OSError, ValueError, KeyError, TypeError) as exc:
        return None, local, {'unavailable': str(exc)}
