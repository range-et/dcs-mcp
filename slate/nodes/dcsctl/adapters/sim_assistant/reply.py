def reply(store: ChatStore, chat: str, text: str, key: str, stop: threading.Event, *, on_progress: Callable[[str], None] | None = None) -> str:
    settings = store.settings()
    local = settings.local_interpreter == 'lfm'
    if not key and not local:
        return 'Cloud assistant is not configured. Set OPENROUTER_API_KEY or save a key in Settings. Use /workflow, /commands, /bindings, /telemetry <topic>, or /read <field ID> directly.'
    messages: list[dict[str, Any]] = [{'role': 'system', 'content': SYSTEM}]
    history = [{'role': r['role'], 'content': r['text'][:3000]} for r in store.messages(chat)[-12:]]
    messages.extend(history)
    if not history or history[-1] != {'role': 'user', 'content': text[:3000]}:
        messages.append({'role': 'user', 'content': text[:3000]})
    discovered: dict[str, tuple[str, str, str, str]] = {}
    observed_live = False
    for _turn in range(8):
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        if on_progress:
            on_progress('Asking local LFM…' if local else f'Asking OpenRouter ({settings.cloud_model})…')
        try:
            message = _complete(settings.cloud_model, key, messages, local)
        except urllib.error.HTTPError as exc:
            if local and key:
                local = False
                continue
            if exc.code == 401:
                return 'OpenRouter rejected the API key (HTTP 401: invalid or expired). Update OPENROUTER_API_KEY or save a new key in Settings.'
            if exc.code == 402:
                return 'OpenRouter returned HTTP 402 (insufficient credits). Switch to a free model or add credits.'
            return f'OpenRouter returned HTTP {exc.code}. Check model and provider settings.'
        except (OSError, ValueError, KeyError, TypeError):
            if local and key:
                local = False
                continue
            return 'Language model unavailable. Use /workflow or /commands, or check the provider in Settings.'
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        calls = message.get('tool_calls')
        if not calls:
            ans = message.get('content')
            if not isinstance(ans, str) or not ans.strip():
                return 'No answer returned.'
            ungrounded = check_live_state_grounding(text, ans, observed_live)
            return ungrounded if ungrounded else ans[:8000]
        if not isinstance(calls, list) or not (1 <= len(calls) <= 8):
            return 'The assistant returned an invalid tool request. No command sent.'
        readonly = {'simulator_status', 'list_workflows', 'get_workflow', 'search_commands', 'search_bindings', 'search_telemetry', 'read_telemetry'}
        if not all(isinstance(c, dict) and isinstance(c.get('id'), str) and c.get('type') == 'function' and isinstance(c.get('function'), dict) for c in calls) or (len(calls) > 1 and any(c['function'].get('name') not in readonly for c in calls)):
            return 'The assistant returned an invalid tool request. No command sent.'
        messages.append(message)
        for item in calls:
            tname = item['function'].get('name', 'tool')
            if on_progress:
                on_progress(f'Running {tname}…')
            done, local, res = _step_tool(store, settings, item, key, local, discovered, stop, text, observed_live)
            if tname == 'read_telemetry' and not res.get('unavailable') and isinstance(res.get('observed') or res.get('fields'), dict) and any((not isinstance(v, dict) and v is not None) or (isinstance(v, dict) and not v.get('unavailable') and v.get('value') is not None) for v in (res.get('observed') or res.get('fields') or {}).values()):
                observed_live = True
            if done is not None:
                return done
            messages.append({'role': 'tool', 'tool_call_id': item['id'], 'content': json.dumps(res)})
    return 'Observation limit reached. Narrow the question or use /workflow or /telemetry <topic>.'
