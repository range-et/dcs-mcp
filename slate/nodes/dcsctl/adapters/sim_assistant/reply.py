def reply(store: ChatStore, chat: str, text: str, key: str, stop: threading.Event, *, on_progress: Callable[[str], None] | None = None) -> str:
    settings = store.settings()
    local_pref = settings.local_interpreter == 'lfm'
    if not key and not local_pref:
        return 'Cloud assistant is not configured. Set OPENROUTER_API_KEY or save a key in Settings. Use /workflow, /commands, /bindings, /telemetry <topic>, or /read <field ID> directly.'
    if getattr(settings, 'confirm_destructive', True) and not is_question_or_negated_action(text):
        g_st, g_msg = evaluate_repeat_guard(text)
        if g_st == 'repeat_required':
            return 'Command not confirmed: Enable cockpit commands in Settings first. No automatic retry.' if not settings.commands_enabled else g_msg
    discovered: dict[str, tuple[str, str, str, str]] = {}
    system, tools = _request_context(settings, text, discovered)
    sig = extract_route_signals(system)
    r_ac = sig.aircraft.split(' (', 1)[0].split(' [', 1)[0].strip()
    r_sim = 'dcs' if sig.is_dcs else ('bms' if sig.supports_power else 'nuclear_option')
    route_dec, local_sys, local_tools = route_turn_flow(text, local_pref, bool(key), system, tools)
    local, slim, turn_id = (route_dec.target == 'local'), (route_dec.target == 'local' and bool(local_sys)), uuid.uuid4().hex[:12]
    messages, observed_live = _build_turn_messages(store, chat, system, text), _context_observed_live(system, text)
    executed: list[str] = []
    for _turn in range(8):
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        if on_progress:
            on_progress('Asking local LFM…' if local else f'Asking OpenRouter ({settings.cloud_model})…')
        _LAST_USAGE.value = None
        turn_msgs = [{'role': 'system', 'content': local_sys}, {'role': 'user', 'content': text[:3000]}] if (slim and _turn == 0) else messages
        turn_tools = local_tools if (slim and _turn == 0) else ([t for t in tools if t['function']['name'] == 'answer'] if _turn == 7 else tools)
        try:
            message = _complete(settings.cloud_model, key, turn_msgs, local, turn_tools)
        except (urllib.error.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
            if local and key:
                local = slim = False
                continue
            return _http_error_text(exc.code) if isinstance(exc, urllib.error.HTTPError) else 'Language model unavailable. Use /workflow or /commands, or check the provider in Settings.'
        trace_store.record_llm_usage(store, 'lfm' if local else 'openrouter', 'lfm' if local else settings.cloud_model, getattr(_LAST_USAGE, 'value', None), route_reason=route_dec.reason, local_mode=route_dec.local_mode, aircraft=r_ac, sim=r_sim, utterance=text, escalated=(route_dec.target == 'local' and not local), turn_id=turn_id)
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        calls = message.get('tool_calls')
        if not calls:
            ans = message.get('content')
            return (answer_grounding_flow(text, ans, observed_live, bool(executed)) or ans[:8000]) if isinstance(ans, str) and ans.strip() else 'No answer returned.'
        if not _valid_tool_calls(calls, {t['function']['name'] for t in turn_tools}):
            return f"Executed {' -> '.join(executed)}; later tool request was invalid." if executed else 'The assistant returned an invalid tool request. No command sent.'
        if slim and not key and any(c['function'].get('name') == 'escalate' for c in calls):
            slim = False
            continue
        was_local = local
        messages.append(message)
        finished, local, observed_live = _run_turn_calls(store, settings, calls, key, local, discovered, stop, text, observed_live, chat, executed, messages, on_progress)
        if finished is not None:
            return finished
        reset = (was_local and not local) or (slim and not key)
        if reset:
            slim = False
            if reset and not executed:
                prior = [str(m.get('content', '')) for m in messages if m.get('role') == 'tool' and 'escalated' not in str(m.get('content', ''))][-2:]
                messages = _build_turn_messages(store, chat, system, text) + ([{'role': 'system', 'content': 'Prior local tool: ' + ' | '.join(prior)[:2000]}] if prior else [])
    return ' -> '.join(executed) if executed else 'Observation limit reached. Narrow the question or use /workflow or /telemetry <topic>.'
