def _ensure_schema(store: ChatStore) -> None:
    with _SCHEMA_LOCK, store.connect() as db:
        db.executescript(
            'CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, chat TEXT, aircraft TEXT, session TEXT, route TEXT, utterance TEXT, reply TEXT, outcome TEXT, created REAL); '
            'CREATE TABLE IF NOT EXISTS feedback(seq INTEGER PRIMARY KEY, chat TEXT, request_id TEXT, verdict TEXT, note TEXT, created REAL); '
            'CREATE TABLE IF NOT EXISTS llm_usage(seq INTEGER PRIMARY KEY, provider TEXT, model TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, cost_usd REAL, created REAL, tier TEXT DEFAULT "", route_reason TEXT DEFAULT "", local_mode TEXT DEFAULT "", aircraft TEXT DEFAULT "", sim TEXT DEFAULT "", utterance_key TEXT DEFAULT "", escalated INTEGER DEFAULT 0, turn_id TEXT DEFAULT ""); '
            'CREATE TABLE IF NOT EXISTS llm_usage_archive(tier TEXT PRIMARY KEY, calls INTEGER DEFAULT 0, prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0, cost_usd REAL DEFAULT 0.0, escalated_calls INTEGER DEFAULT 0);'
        )
        cols = {str(r[1]) for r in db.execute('PRAGMA table_info(llm_usage)').fetchall()}
        for col, ddl in (
            ('tier', "TEXT DEFAULT ''"),
            ('route_reason', "TEXT DEFAULT ''"),
            ('local_mode', "TEXT DEFAULT ''"),
            ('aircraft', "TEXT DEFAULT ''"),
            ('sim', "TEXT DEFAULT ''"),
            ('utterance_key', "TEXT DEFAULT ''"),
            ('escalated', 'INTEGER DEFAULT 0'),
            ('turn_id', "TEXT DEFAULT ''"),
        ):
            if col not in cols:
                try:
                    db.execute(f'ALTER TABLE llm_usage ADD COLUMN {col} {ddl}')
                except sqlite3.OperationalError as exc:
                    if 'duplicate column name' not in str(exc).lower():
                        raise
