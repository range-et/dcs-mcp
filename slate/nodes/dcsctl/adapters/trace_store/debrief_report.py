def debrief_report(store: ChatStore, chat: str) -> str:
    _ensure_schema(store)
    with store.connect() as db:
        tr_rows = [dict(r) for r in db.execute('SELECT * FROM traces WHERE chat=? ORDER BY created', (chat,)).fetchall()]
        fb_rows = [dict(r) for r in db.execute(
            'SELECT f.request_id, f.verdict, f.note, t.aircraft, t.utterance '
            'FROM feedback f LEFT JOIN traces t ON t.id = f.request_id '
            'WHERE f.chat=? ORDER BY f.seq', (chat,)
        ).fetchall()]
    base = format_debrief(tr_rows, fb_rows)
    u = usage_summary(store)
    total = u['total_calls'] + int(u.get('zero_llm_calls', 0))
    return f"{base}\n{u['summary']}" if total > 0 else base
