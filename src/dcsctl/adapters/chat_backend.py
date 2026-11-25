# SPDX-License-Identifier: GPL-3.0-or-later
"""Proposal-only routing and cancellable supervised relay."""

import json
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, override

from dcsctl.adapters import (
    command_dialogue,
    credentials,
    module_commands,
    sim_assistant,
    slash_commands,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.cloud_commands import interpret as cloud_interpret
from dcsctl.adapters.command_chat import try_reply
from dcsctl.adapters.command_routing import reply as natural_reply
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.natural_commands import Gear, Intent, recognize_common


class NoRedirect(urllib.request.HTTPRedirectHandler):
    @override
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def cloud_reply(store: ChatStore, chat: str, api_key: str) -> str:
    if not api_key.strip():
        raise ValueError("OpenRouter needs an API key in Settings (stored in memory only).")
    payload = {
        "model": store.settings().cloud_model,
        "messages": [
            {
                "role": "system",
                "content": "You are Joker 2, a DCS flight-simulator "
                "chat assistant. You cannot execute cockpit actions or observe the simulator. "
                "Never claim an action was executed or state observed. Discuss simulation only.",
            },
            *[{"role": row["role"], "content": row["text"]} for row in store.messages(chat)[-20:]],
        ],
        "max_tokens": 1024,
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=45) as response:
            raw = response.read(65537)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"OpenRouter returned HTTP {exc.code}; check key, model and credits."
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("OpenRouter could not be reached within the request timeout.") from None
    if len(raw) > 65536:
        raise ValueError("OpenRouter response exceeds size limit.")
    try:
        content = json.loads(raw)["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ValueError("OpenRouter returned an invalid chat response.") from None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("OpenRouter returned no text response.")
    return content[:8000]


def _review_current(  # noqa: PLR0913, PLR0917 - request settings and proposal identity
    store: ChatStore,
    chat: str,
    original: ChatSettings,
    intent: Intent,
    aircraft: str,
    session: str,
    uncertain: bool,
) -> str | None:
    if store.settings() != original:
        return (
            "Command settings changed during recognition. "
            "Please repeat the action. No command sent."
        )
    return command_dialogue.review(store, chat, intent, aircraft, session, uncertain)


def respond(
    store: ChatStore, chat: str, text: str, stop: threading.Event, api_key: str = ""
) -> str:
    settings = store.settings()
    try:
        if stop.is_set():
            raise InterruptedError("Request cancelled.")
        key = credentials.load(store.path.parent) or api_key.strip()
        if settings.router == "catalogue":
            result = slash_commands.reply(store, chat, text, stop)
            if result is None:
                result = sim_assistant.reply(store, chat, text, key, stop)
        else:
            result = _respond(store, chat, text, stop, key)
    except InterruptedError:
        raise
    except (DcsctlError, ValueError, OSError) as exc:
        if not settings.debug_execution:
            raise
        result = f"Blocked: {exc}"
    if settings.debug_execution:
        if settings.router == "catalogue":
            return result + "\n[Debug] " + module_commands.detected_module(settings.dcs_dir)
        return (
            f"[Debug] {module_commands.detected_module(settings.dcs_dir)}; "
            f"cockpit permission={settings.commands_enabled}; "
            f"gear permission={settings.gear_enabled}. "
            "Execution checks enforced: aircraft/session, freshness, pause/single-player, "
            "installed control/interface/bounds, cancellation; "
            "verified gear envelope where supported.\n" + result
        )
    return result


def _respond(  # noqa: PLR0911, PLR0912 - separate catalogue, local model and cloud dispatch
    store: ChatStore, chat: str, text: str, stop: threading.Event, api_key: str = ""
) -> str:
    if stop.is_set():
        raise InterruptedError("Request cancelled.")
    settings = store.settings()
    router = settings.router
    dialogue_reply = command_dialogue.handle(store, chat, text, stop)
    if dialogue_reply is not None:
        return dialogue_reply
    common = recognize_common(text) if router != "relay" else None
    if common is not None and not settings.dcs_dir:
        if isinstance(common, Gear) and not settings.gear_enabled:
            return (
                f"Proposal only ({router}): landing gear {common.state}. "
                "No cockpit action was sent. "
                "Configure a profile and enable gear commands to execute."
            )
        return "Configure the DCS Saved Games profile in Settings. No command sent."
    try:
        command_reply = None if common is not None else try_reply(settings, text, stop)
    except InvalidInputError:
        if router == "relay":
            raise
        command_reply = None
    if command_reply is not None:
        return command_reply
    if router != "relay" and settings.dcs_dir:
        interpreted = natural_reply(
            settings,
            text,
            stop,
            fallback=(
                lambda aircraft, phrase: cloud_interpret(
                    aircraft,
                    phrase,
                    settings.cloud_model,
                    api_key,
                    stop,
                    profile=Path(settings.dcs_dir),
                    history=store.messages(chat),
                )
            )
            if settings.backend == "openrouter" and api_key.strip()
            else None,
            review=lambda intent, aircraft, session, uncertain: _review_current(
                store, chat, settings, intent, aircraft, session, uncertain
            ),
            full_catalogue=True,
        )
        if interpreted is not None:
            return interpreted
    if stop.is_set():
        raise InterruptedError("Request cancelled.")
    if router != "relay" and settings.dcs_dir and not api_key.strip():
        return (
            "I couldn't resolve that locally. Please specify one aircraft control and the "
            "state you want, or use commands <word> to browse. No command sent."
        )
    if store.settings().backend == "openrouter":
        return cloud_reply(store, chat, api_key)
    ident = store.enqueue(chat, text)
    try:
        while not stop.wait(0.4):
            reply = store.receive(ident)
            if reply is not None:
                return reply
        raise InterruptedError("Request cancelled.")
    finally:
        store.cancel(ident)


class NativeMailbox:
    """One bounded request at a time; text never becomes Lua or a command."""

    def __init__(self, dcs_dir: Path) -> None:
        self.folder = dcs_dir / "dcsctl/chat"
        self.seen = ""

    def read(self) -> tuple[str, str] | None:
        path = self.folder / "native-request.txt"
        if not path.exists():
            return None
        with path.open("rb") as source:
            data = source.read(4067)
        if len(data) > 4066:
            raise ValueError("Native request exceeds size limit.")
        ident, separator, body = data.partition(b"\n")
        request_id = ident.decode("ascii")
        if not separator or not re.fullmatch(r"[0-9-]{1,64}", request_id):
            raise ValueError("Invalid native request ID.")
        if len(body) > 4000:
            raise ValueError("Native request text exceeds size limit.")
        text = body.decode("utf-8").strip()
        if not text:
            raise ValueError("Native request is empty.")
        response = self.folder / "native-response.txt"
        if request_id == self.seen:
            return None
        if not self._claim(request_id):
            self.seen = request_id
            return None
        if response.exists():
            with response.open("rb") as source:
                previous = source.read(65).split(b"\n", 1)[0]
            if previous == ident:
                self.seen = request_id
                return None
        self.seen = request_id
        return request_id, text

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

    def write(self, ident: str, text: str) -> None:
        if not re.fullmatch(r"[0-9-]{1,64}", ident):
            raise ValueError("Invalid native reply ID.")
        self.folder.mkdir(parents=True, exist_ok=True)
        # Trim on a character boundary, leaving room for the response identifier.
        body = text.encode("utf-8")[:11900].decode("utf-8", errors="ignore")
        temporary = self.folder / "native-response.tmp"
        temporary.write_text(f"{ident}\n{body}", encoding="utf-8", newline="\n")
        temporary.replace(self.folder / "native-response.txt")
