def record_trace(store: ChatStore, chat: str, aircraft: str, session: str, route: str, utterance: str, reply_text: str) -> str:
    _ensure_schema(store)
    req_id = 'r-' + uuid.uuid4().hex[:8]
    safe_u = redact_secrets(utterance)[:1000]
    safe_r = redact_secrets(reply_text)[:2000]
    outcome = classify_trace_outcome(reply_text)
    with store.connect() as db:
        db.execute(
            'INSERT INTO traces VALUES(?,?,?,?,?,?,?,?,?)',
            (req_id, chat, aircraft, session, route, safe_u, safe_r, outcome, time.time())
        )
        db.execute(
            'DELETE FROM traces WHERE id NOT IN (SELECT id FROM traces ORDER BY created DESC LIMIT 500)'
        )
    return req_id
