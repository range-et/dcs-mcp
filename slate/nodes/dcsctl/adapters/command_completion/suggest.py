def suggest(store: ChatStore, chat: str, text: str) -> tuple[str, ...]:
    if not text or len(text) > 4000 or not store.settings().dcs_dir:
        return ()
    profile = Path(store.settings().dcs_dir)
    state = dcs_tools.identity(profile)
    key = (str(profile.resolve()), state['aircraft'], state['session'])
    prefix = text.lower()
    if prefix.startswith('/'):
        with _lock:
            cached = _cache.get(key)
        if cached is None or cached[0] < time.monotonic():
            tools = dcs_tools.commands(profile, state['aircraft'])
            choices = (*tuple('/' + name for name in names([tool.label for tool in tools])), '/workflow', '/workflows', '/bindings', '/trackir', '/feedback', '/debrief', '/commands', '/telemetry', '/read', '/status', '/cancel')
            with _lock:
                _cache.clear()
                _cache[key] = (time.monotonic() + 30, choices)
        else:
            choices = cached[1]
    else:
        with slash_commands._lock:
            prompt = slash_commands._pending.get((str(store.path.resolve()), chat))
        if prompt is None or prompt.value or prompt.expires < time.monotonic() or (prompt.aircraft, prompt.session) != (state['aircraft'], state['session']):
            return ()
        choices = names([tool.label for tool in prompt.tools])
    return tuple(choice for choice in choices if choice.startswith(prefix) and choice != prefix)[:5]
