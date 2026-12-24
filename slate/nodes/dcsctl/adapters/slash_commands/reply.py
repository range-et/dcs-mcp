def reply(store: ChatStore, chat: str, text: str, stop: threading.Event) -> str | None:
    key = (str(store.path.resolve()), chat)
    text = text.strip()
    with _lock:
        pending = _pending.get(key)
    if not text.startswith('/') and pending is None:
        return None
    if stop.is_set():
        raise InterruptedError('Command cancelled.')
    low = text.lower()
    if low == '/cancel':
        with _lock:
            _pending.pop(key, None)
        return 'Cancelled.'
    settings = store.settings()
    profile = Path(settings.dcs_dir) if settings.dcs_dir else Path('.')
    offline = _offline_slash(store, profile, chat, text, stop) if (settings.dcs_dir or low in ('/debrief', '/feedback') or low.startswith('/feedback ')) else None
    if offline is not None:
        with _lock:
            _pending.pop(key, None)
        return offline
    if not settings.dcs_dir:
        return 'Configure the DCS profile in Settings.'
    state = dcs_tools.identity(profile)
    if not text.startswith('/') and pending is not None:
        return _pending_reply(store, key, pending, state, text, stop)
    with _lock:
        _pending.pop(key, None)
    query = text[1:].strip()
    head, _, tail = query.partition(' ')
    if head == 'status':
        return json.dumps(state, ensure_ascii=False, indent=2)
    if head == 'telemetry':
        return json.dumps(dcs_tools.telemetry_fields(profile, tail), ensure_ascii=False, indent=2)
    if head == 'read':
        return json.dumps(dcs_tools.observe(profile, tail.split()), ensure_ascii=False, indent=2)
    backseater = _backseater_slash(profile, state['aircraft'], head, tail, chat_key=key, session=state['session'])
    if backseater is not None:
        return backseater
    if head in ('commands', 'help'):
        query = tail
    tools = dcs_tools.commands(profile, state['aircraft'])
    exact_id = [t for t in tools if dcs_tools.command_id(t) == head]
    prompt = Prompt(state['aircraft'], state['session'], (), time.monotonic() + 120)
    if exact_id:
        if tail and not exact_id[0].value_schema:
            return 'This command takes no value.'
        return _finish(store, key, prompt, exact_id[0], tail or None, stop)
    selected = _choose(tools, query) or tuple(t for t in tools if dcs_tools.matches(t.label, query))
    if head not in ("commands", "help") and query and len(selected) == 1:
        return _finish(store, key, prompt, selected[0], None, stop)
    if not selected and tail and head not in ('commands', 'help'):
        inl = _inline_value_match(tools, query, head, tail)
        if inl is not None:
            return _finish(store, key, prompt, inl[0], inl[1], stop)
    if not selected:
        return 'No matching installed control. Use /workflow, /commands, /bindings, or /<control words>.'
    prompt.tools = selected[:30]
    _remember(key, prompt)
    return _menu(prompt)
