def _claim(self, request_id: str) -> bool:
    """Durably consume before dispatch: a crash may lose a request, never replay it."""
    db = sqlite3.connect(self.folder / "native-consumed.sqlite3", timeout=2)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS consumed(id TEXT PRIMARY KEY)")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM consumed WHERE id=?", (request_id,)).fetchone():
                return False
            if db.execute("SELECT count(*) FROM consumed").fetchone()[0] >= 10000:
                raise ValueError(
                    "Native consumed-request limit reached; refusing new requests."
                )
            db.execute("INSERT INTO consumed VALUES(?)", (request_id,))
        return True
    finally:
        db.close()
