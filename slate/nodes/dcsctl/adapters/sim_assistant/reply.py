def reply(
    store: ChatStore,
    chat: str,
    text: str,
    key: str,
    stop: threading.Event,
    *,
    on_progress: Callable[[str], None] | None = None,
) -> str:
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
    turn_id = uuid.uuid4().hex[:12]
    live_ctx = system[len(SYSTEM):].strip() if system.startswith(SYSTEM) else system
    executed: list[str] = []
    traj_steps: list[dict[str, Any]] = []
    ctx: dict[str, Any] = {
        'chat': chat, 'text': text, 'key': key, 'system': system, 'tools': tools,
        'route_dec': route_dec, 'local_sys': local_sys, 'local_tools': local_tools,
        'discovered': discovered, 'r_ac': r_ac, 'r_sim': r_sim, 'turn_id': turn_id,
        'executed': executed, 'traj_steps': traj_steps, 'messages': []
    }
    out = ''
    status = 'ok'
    try:
        out = _reply_loop(store, settings, ctx, stop, on_progress)
        return out
    except InterruptedError:
        status = 'cancelled'
        raise
    finally:
        trace_store.record_turn_trajectory(store, {
            'turn_id': turn_id, 'chat_id': chat, 'sim': r_sim, 'aircraft': r_ac,
            'route_target': route_dec.target, 'route_reason': route_dec.reason,
            'local_mode': route_dec.local_mode, 'status': status, 'utterance': text,
            'live_context': live_ctx, 'tools': tools,
            'tools_offered': [t['function']['name'] for t in tools],
            'messages': ctx['messages'], 'steps': traj_steps, 'executed': executed,
            'reply': out
        })
