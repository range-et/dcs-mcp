# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded local chat history and supervised relay. No network listener."""

import os
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from dcsctl.core.chat import ChatSettings, ChatText

TEXT = TypeAdapter(ChatText)
TTL = 150


def default_home(profile: str = "") -> Path:
    selected = (profile or os.environ.get("DCSCTL_PROFILE", "")).strip().lower()
    if selected not in ("", "prod", "dev"):
        raise ValueError(f"Unknown Joker profile {selected!r}; use 'prod' or 'dev'.")
    folder = "dcsctl/dev" if selected == "dev" else "dcsctl/chat"
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / folder


def read_settings(home: Path) -> ChatSettings:
    """Saved settings without creating or changing anything; defaults when none exist."""
    path = home / "chat.sqlite3"
    if not path.is_file():
        return ChatSettings()
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        row = db.execute("SELECT value FROM settings WHERE id=1").fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):  # locked or damaged: never guess defaults
            raise
        row = None  # schema not created yet: an interrupted first run
    finally:
        db.close()
    return ChatSettings.model_validate_json(row[0]) if row else ChatSettings()


class ChatStore:
    def __init__(self, home: Path) -> None:
        home.mkdir(parents=True, exist_ok=True)
        self.path = home / "chat.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, title TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS messages(
                    seq INTEGER PRIMARY KEY, chat TEXT REFERENCES chats(id) ON DELETE CASCADE,
                    role TEXT, text TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS requests(
                    id TEXT PRIMARY KEY, chat TEXT REFERENCES chats(id) ON DELETE CASCADE,
                    text TEXT, created REAL, status TEXT, reply TEXT);
                CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, value TEXT);
            """)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def new_chat(self, title: str = "New chat") -> str:
        ident = uuid.uuid4().hex
        with self.connect() as db:
            if db.execute("SELECT count(*) FROM chats").fetchone()[0] >= 100:
                raise ValueError("History limit reached (100 chats); delete a chat first.")
            db.execute("INSERT INTO chats VALUES(?,?,?)", (ident, title[:80], time.time()))
        return ident

    def chats(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM chats ORDER BY created DESC")]

    def delete(self, chat: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM chats WHERE id=?", (chat,))

    def messages(self, chat: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT role,text FROM messages WHERE chat=? ORDER BY seq", (chat,)
                )
            ]

    def append(self, chat: str, role: str, text: str) -> None:
        text = TEXT.validate_python(text)
        with self.connect() as db:
            db.execute(
                "INSERT INTO messages(chat,role,text,created) VALUES(?,?,?,?)",
                (chat, role, text, time.time()),
            )
            db.execute(
                "DELETE FROM messages WHERE chat=? AND seq NOT IN "
                "(SELECT seq FROM messages WHERE chat=? ORDER BY seq DESC LIMIT 200)",
                (chat, chat),
            )
            if role == "user":
                db.execute(
                    "UPDATE chats SET title=? WHERE id=? AND title='New chat'", (text[:60], chat)
                )

    def settings(self) -> ChatSettings:
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE id=1").fetchone()
        return ChatSettings.model_validate_json(row[0]) if row else ChatSettings()

    def save_settings(self, settings: ChatSettings) -> None:
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(1,?)", (settings.model_dump_json(),))

    def enqueue(self, chat: str, text: str) -> str:
        text = TEXT.validate_python(text)
        ident = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM requests WHERE created<?", (time.time() - TTL,))
            if db.execute("SELECT count(*) FROM requests").fetchone()[0] >= 32:
                raise ValueError("Relay queue full; wait for replies or expiry.")
            db.execute(
                "INSERT INTO requests VALUES(?,?,?,?,?,NULL)",
                (ident, chat, text, time.time(), "pending"),
            )
        return ident

    def pending(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id,chat,text,created FROM requests "
                "WHERE status='pending' AND created>=? ORDER BY created",
                (time.time() - TTL,),
            ).fetchall()
        result = [dict(row) for row in rows]
        for item in result:
            item["context"] = self.messages(item["chat"])[-20:]
        return result

    def reply(self, ident: str, text: str) -> None:
        text = TEXT.validate_python(text)
        with self.connect() as db:
            result = db.execute(
                "UPDATE requests SET reply=?,status='ready' "
                "WHERE id=? AND status='pending' AND created>=?",
                (text, ident, time.time() - TTL),
            )
            if result.rowcount != 1:
                raise ValueError("Request missing, expired, cancelled, or already answered.")

    def receive(self, ident: str) -> str | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM requests WHERE id=?", (ident,)).fetchone()
            if row is None or row["created"] < time.time() - TTL:
                raise TimeoutError("Supervised relay expired; the assistant must be monitoring.")
            return str(row["reply"]) if row["status"] == "ready" else None

    def cancel(self, ident: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM requests WHERE id=?", (ident,))
