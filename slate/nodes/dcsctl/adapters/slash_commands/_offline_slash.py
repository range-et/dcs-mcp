def _offline_slash(store: ChatStore, profile: Path, chat: str, text: str, stop: threading.Event) -> str | None:
    low = text.lower()
    if low == '/debrief':
        return trace_store.debrief_report(store, chat)
    if low == '/feedback' or low.startswith('/feedback '):
        return trace_store.record_feedback(store, chat, text[9:].strip())
    if low == '/trackir' or low.startswith('/trackir '):
        return _trackir_reply(profile, text[8:].strip())
    if text.startswith('/mission ') or text == '/flight':
        return _mission_reply(store, text, stop)
    if text == '/bindings' or text.startswith('/bindings '):
        return _bindings_reply(profile, text[9:].strip())
    if low in ('/workflow', '/workflows') or low.startswith(('/workflow ', '/workflows ')):
        return _workflow_reply(profile, text.partition(' ')[2].strip())
    if low == '/scenario' or low.startswith('/scenario '):
        return _ops_slash(store, profile, chat, 'scenario', text.partition(' ')[2].strip(), stop)
    return None
