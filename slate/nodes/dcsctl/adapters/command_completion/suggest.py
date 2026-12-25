def suggest(store: ChatStore, chat: str, text: str) -> tuple[str, ...]:
    if not isinstance(text, str) or len(text) > 4000 or not store.settings().dcs_dir:
        return ()
    profile = Path(store.settings().dcs_dir)
    state = dcs_tools.identity(profile)
    key = (str(profile.resolve()), state['aircraft'], state['session'])
    prefix = text.lower()
    if prefix.startswith('/'):
        with slash_commands._lock:
            cached = _cache.get(key)
        if cached is None or cached[0] < time.monotonic():
            tools = dcs_tools.commands(profile, state['aircraft'])
            choices = (
                *tuple('/' + name for name in names([tool.label for tool in tools])),
                '/workflow', '/workflows', '/bindings', '/trackir',
                '/feedback', '/debrief', '/commands', '/telemetry',
                '/read', '/status', '/cancel'
            )
            with slash_commands._lock:
                _cache.clear()
                _cache[key] = (time.monotonic() + 30, choices)
            return tuple(c for c in choices if c.startswith(prefix) and c != prefix)[:5]
        else:
            choices = cached[1]
            return tuple(c for c in choices if c.startswith(prefix) and c != prefix)[:5]
    else:
        with slash_commands._lock:
            prompt = slash_commands._pending.get((str(store.path.resolve()), chat))
            if prompt is None or prompt.value or prompt.expires < time.monotonic() or (prompt.aircraft, prompt.session) != (state['aircraft'], state['session']):
                return ()
            choices = names([tool.label for tool in prompt.tools])
            return tuple(c for c in choices if c.startswith(prefix) and c != prefix)[:5]
_cache = {}
