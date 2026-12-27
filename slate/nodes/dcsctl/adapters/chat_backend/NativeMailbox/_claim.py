def _claim(self, request_id: str) -> bool:
    self.folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(self.folder / 'native-consumed.sqlite3', timeout=2)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS consumed(id TEXT PRIMARY KEY)')
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM consumed WHERE id=?', (request_id,)).fetchone():
                return False
            if db.execute('SELECT count(*) FROM consumed').fetchone()[0] >= 10000:
                db.execute('DELETE FROM consumed WHERE rowid IN (SELECT rowid FROM consumed ORDER BY rowid ASC LIMIT 5000)')
            db.execute('INSERT INTO consumed VALUES(?)', (request_id,))
            return True
    finally:
        db.close()
