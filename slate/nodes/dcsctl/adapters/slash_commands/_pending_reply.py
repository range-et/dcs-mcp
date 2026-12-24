def _pending_reply(  # noqa: PLR0913, PLR0917
    store: ChatStore,
    key: tuple[str, str],
    pending: Prompt,
    state: dict[str, str],
    text: str,
    stop: threading.Event,
) -> str:
    if pending.expires < time.monotonic() or (pending.aircraft, pending.session) != (
        state["aircraft"],
        state["session"],
    ):
        with _lock:
            _pending.pop(key, None)
        return "Command expired or aircraft changed. Start the slash command again."
    if pending.value:
        return _finish(store, key, pending, pending.tools[0], text, stop)
    selected = _choose(pending.tools, text)
    if len(selected) == 1:
        return _finish(store, key, pending, selected[0], None, stop)
    return _menu(pending)
