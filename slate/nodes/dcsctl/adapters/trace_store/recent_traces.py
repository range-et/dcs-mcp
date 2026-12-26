def recent_traces(store: ChatStore, limit: int = 20) -> list[dict[str, Any]]:
    _ensure_schema(store)
    lim = max(1, min(limit, 100))
    with store.connect() as db:
        rows = db.execute(
            'SELECT id, chat, aircraft, session, route, utterance, reply, outcome, created FROM traces ORDER BY created DESC LIMIT ?',
            (lim,)
        ).fetchall()
    return [dict(r) for r in reversed(rows)]
