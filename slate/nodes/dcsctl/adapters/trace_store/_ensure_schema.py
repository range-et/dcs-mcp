def _ensure_schema(store: ChatStore) -> None:
    with store.connect() as db:
        db.executescript(
            'CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, chat TEXT, aircraft TEXT, session TEXT, route TEXT, utterance TEXT, reply TEXT, outcome TEXT, created REAL); '
            'CREATE TABLE IF NOT EXISTS feedback(seq INTEGER PRIMARY KEY, chat TEXT, request_id TEXT, verdict TEXT, note TEXT, created REAL); '
            'CREATE TABLE IF NOT EXISTS llm_usage(seq INTEGER PRIMARY KEY, provider TEXT, model TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, cost_usd REAL, created REAL);'
        )
