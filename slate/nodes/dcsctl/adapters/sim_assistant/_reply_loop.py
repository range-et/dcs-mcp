def _reply_loop(store: ChatStore, settings: Any, ctx: dict[str, Any], stop: threading.Event, on_progress: Callable[[str], None] | None) -> str:
    chat, text, key, system, tools, route_dec, local_sys, local_tools, discovered, r_ac, r_sim, turn_id, executed, traj_steps = (
        ctx['chat'], ctx['text'], ctx['key'], ctx['system'], ctx['tools'], ctx['route_dec'], ctx['local_sys'], ctx['local_tools'],
        ctx['discovered'], ctx['r_ac'], ctx['r_sim'], ctx['turn_id'], ctx['executed'], ctx['traj_steps'])
    local, slim = (route_dec.target == 'local'), (route_dec.target == 'local' and bool(local_sys))
    messages, observed_live = _build_turn_messages(store, chat, system, text), _context_observed_live(system, text)
    ctx['messages'] = messages
    for _turn in range(8):
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        if on_progress:
            on_progress('Asking local LFM…' if local else f'Asking OpenRouter ({settings.cloud_model})…')
        _LAST_USAGE.value = None
        turn_msgs = [{'role': 'system', 'content': local_sys}, {'role': 'user', 'content': text[:3000]}] if (slim and _turn == 0) else messages
        turn_tools = local_tools if (slim and _turn == 0) else ([t for t in tools if t['function']['name'] == 'answer'] if _turn == 7 else tools)
        prov, mdl = ('lfm', 'lfm') if local else ('openrouter', settings.cloud_model)
        t0, sent_snap, shown_names = time.monotonic(), list(turn_msgs), [t['function']['name'] for t in turn_tools]
        try:
            message = _complete(settings.cloud_model, key, turn_msgs, local, turn_tools)
        except (urllib.error.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
            traj_steps.append({'step': _turn, 'provider': prov, 'model': mdl, 'latency_ms': round((time.monotonic() - t0) * 1000), 'tools_shown': shown_names, 'messages_sent': sent_snap, 'error': str(exc)})
            if local and key:
                local = slim = False
                continue
            return _http_error_text(exc.code) if isinstance(exc, urllib.error.HTTPError) else 'Language model unavailable. Use /workflow or /commands, or check the provider in Settings.'
        lat_ms, u_val = round((time.monotonic() - t0) * 1000), getattr(_LAST_USAGE, 'value', None)
        trace_store.record_llm_usage(store, prov, mdl, u_val, route_reason=route_dec.reason, local_mode=route_dec.local_mode, aircraft=r_ac, sim=r_sim, utterance=text, escalated=(route_dec.target == 'local' and not local), turn_id=turn_id)
        step_calls: list[dict[str, Any]] = []
        step_rec: dict[str, Any] = {'step': _turn, 'provider': prov, 'model': mdl, 'latency_ms': lat_ms, 'usage': u_val, 'tools_shown': shown_names, 'messages_sent': sent_snap, 'raw_response': message, 'tool_calls': step_calls}
        traj_steps.append(step_rec)
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        calls = message.get('tool_calls')
        if not calls:
            ctx['messages'] = [*messages, {'role': 'assistant', **message}]
            ans = message.get('content')
            return (answer_grounding_flow(text, ans, observed_live, bool(executed)) or ans[:8000]) if isinstance(ans, str) and ans.strip() else 'No answer returned.'
        if not _valid_tool_calls(calls, set(shown_names)):
            step_rec['invalid_tool_calls'] = calls
            return f"Executed {' -> '.join(executed)}; later tool request was invalid." if executed else 'The assistant returned an invalid tool request. No command sent.'
        if slim and not key and any(c['function'].get('name') == 'escalate' for c in calls):
            slim = False
            continue
        was_local = local
        messages.append(message)
        finished, local, observed_live = _run_turn_calls(store, settings, calls, key, local, discovered, stop, text, observed_live, chat, executed, messages, on_progress, step_calls)
        if finished is not None:
            return finished
        reset = (was_local and not local) or (slim and not key)
        if reset:
            slim = False
        if reset and not executed:
            prior = [str(m.get('content', '')) for m in messages if m.get('role') == 'tool' and 'escalated' not in str(m.get('content', ''))][-2:]
            messages = _build_turn_messages(store, chat, system, text) + ([{'role': 'system', 'content': 'Prior local tool: ' + ' | '.join(prior)[:2000]}] if prior else [])
            ctx['messages'] = messages
    return ' -> '.join(executed) if executed else 'Observation limit reached. Narrow the question or use /workflow or /telemetry <topic>.'
