def _ensure_schema(store: ChatStore) -> None:
    key = str(store.path)
    with _SCHEMA_LOCK:
        if key in _MIGRATED_DBS and store.path.is_file():
            return
        with store.connect() as db:
            db.executescript(
                'CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, chat TEXT, aircraft TEXT, session TEXT, route TEXT, utterance TEXT, reply TEXT, outcome TEXT, created REAL); '
                'CREATE TABLE IF NOT EXISTS feedback(seq INTEGER PRIMARY KEY, chat TEXT, request_id TEXT, verdict TEXT, note TEXT, created REAL); '
                'CREATE TABLE IF NOT EXISTS llm_usage(seq INTEGER PRIMARY KEY, provider TEXT, model TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, cost_usd REAL, created REAL, tier TEXT DEFAULT "", route_reason TEXT DEFAULT "", local_mode TEXT DEFAULT "", aircraft TEXT DEFAULT "", sim TEXT DEFAULT "", utterance_key TEXT DEFAULT "", escalated INTEGER DEFAULT 0);'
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
            ):
                if col not in cols:
                    try:
                        db.execute(f'ALTER TABLE llm_usage ADD COLUMN {col} {ddl}')
                    except sqlite3.OperationalError as exc:
                        if 'duplicate column name' not in str(exc).lower():
                            raise
            _MIGRATED_DBS.add(key)
