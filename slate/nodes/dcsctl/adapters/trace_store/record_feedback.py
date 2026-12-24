def record_feedback(store: ChatStore, chat: str, raw_args: str) -> str:
    _ensure_schema(store)
    parts = raw_args.strip().split()
    valid = {'worked', 'wrong', 'nothing', 'unclear'}
    if not parts or parts[0].lower() not in valid:
        return 'Usage: /feedback <worked|wrong|nothing|unclear> [r-id] [note]'
    verdict = parts[0].lower()
    rest = parts[1:]
    if rest and rest[0].startswith('r-'):
        req_id = rest[0]
        note = redact_secrets(' '.join(rest[1:]))[:500]
    else:
        req_id = ''
        note = redact_secrets(' '.join(rest))[:500]
    with store.connect() as db:
        if req_id:
            row = db.execute(
                'SELECT id, aircraft, utterance FROM traces WHERE id=? AND chat=?',
                (req_id, chat)
            ).fetchone()
        else:
            row = db.execute(
                'SELECT id, aircraft, utterance FROM traces WHERE chat=? ORDER BY created DESC LIMIT 1',
                (chat,)
            ).fetchone()
        if row is None:
            return 'No matching recorded request in this chat to attach feedback.'
        target_id = str(row['id'])
        db.execute(
            'INSERT INTO feedback(chat, request_id, verdict, note, created) VALUES(?,?,?,?,?)',
            (chat, target_id, verdict, note, time.time())
        )
    return f"Recorded [{verdict}] feedback for {target_id} ({row['aircraft']}: '{str(row['utterance'])[:40]}')."
