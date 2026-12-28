def respond(
    store: ChatStore,
    chat: str,
    text: str,
    stop: threading.Event,
    api_key: str = "",
    *,
    on_progress: Callable[[str], None] | None = None,
) -> str:
    settings = store.settings()
    route = 'chat'
    try:
        if stop.is_set():
            raise InterruptedError('Request cancelled.')
        key = credentials.load(store.path.parent) or api_key.strip()
        if settings.router == 'relay':
            route, result = 'relay', _relay_reply(store, chat, text, stop)
        else:
            if on_progress:
                on_progress('Checking command…')
            slashed = slash_commands.reply(store, chat, text, stop)
            route, result = (
                ('slash', slashed)
                if slashed is not None
                else ('assistant', sim_assistant.reply(store, chat, text, key, stop, on_progress=on_progress))
            )
    except InterruptedError:
        raise
    except (DcsctlError, ValueError, OSError) as exc:
        if not settings.debug_execution:
            raise
        result = f'Blocked: {exc}'
    result = (
        re.sub(r'(?:\r?\n[ \t]*\[Debug\][^\r\n]*)+$', '', result).strip() or result
        if route != 'relay'
        else result
    )
    if not text.strip().lower().startswith(('/feedback', '/debrief', '/spend')):
        ac, sess = 'offline', 'offline'
        if settings.dcs_dir:
            try:
                st = bridge_status(Path(settings.dcs_dir))
                ac, sess = st.get('aircraft', '') or 'offline', st.get('session', '') or 'offline'
            except (DcsctlError, OSError, ValueError):
                ac, sess = 'offline', 'offline'
        trace_store.record_trace(store, chat, ac, sess, route, text, result)
        if route == 'slash':
            trace_store.record_llm_usage(store, 'zero_llm', 'slash', None, route_reason='slash', aircraft=ac, utterance=text)
    return (
        result + '\n[Debug] ' + detected_module(settings.dcs_dir, settings.enabled_sims)
        if settings.debug_execution
        else result
    )
