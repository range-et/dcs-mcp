# SPDX-License-Identifier: GPL-3.0-or-later
"""Proposal-only routing and cancellable supervised relay."""

import importlib
import json
import math
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, override

from dcsctl.adapters import command_dialogue
from dcsctl.adapters.actions import live_session, set_gear
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.cloud_commands import interpret as cloud_interpret
from dcsctl.adapters.command_chat import try_reply
from dcsctl.adapters.needle_commands import reply as natural_reply
from dcsctl.core.chat import Proposal, deterministic_proposal
from dcsctl.core.errors import InvalidInputError


class NoRedirect(urllib.request.HTTPRedirectHandler):
    @override
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def needle_proposal(text: str) -> Proposal | None:
    """Optional adapter; complete() can propose calls but never executes them."""
    expected = deterministic_proposal(text)
    if expected is None:
        return None
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    module = importlib.import_module("cactus")
    tool = {
        "name": "landing_gear",
        "description": "Raise or lower the aircraft landing gear.",
        "parameters": {
            "type": "object",
            "properties": {"state": {"type": "string", "enum": ["up", "down"]}},
            "required": ["state"],
            "additionalProperties": False,
        },
    }
    client = module.Cactus(tools=[tool], auto_date=False)
    # Normalize only already-recognized phrases; retain exact grounding below.
    result: Any = client.complete(f"landing gear {expected.state}")
    # Require an unambiguous exact-phrase grounding as well as model confidence.
    if not isinstance(result, dict):
        return None
    confidence = result.get("confidence")
    validation = result.get("validation", {})
    if (
        result.get("success") is not True
        or result.get("type") != "call"
        or not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not math.isfinite(confidence)
        # Provisional proposal threshold only; never an execution authorization.
        or confidence < 0.75
        or confidence > 1
        or result.get("suppressed_calls")
        or not isinstance(validation, dict)
        or any(validation.values())
    ):
        return None
    calls = result.get("function_calls", [])
    if not isinstance(calls, list) or len(calls) != 1:
        return None
    call = calls[0]
    if not isinstance(call, dict) or call.get("name") != expected.action:
        return None
    arguments = call.get("arguments")
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    return expected if arguments == {"state": expected.state} else None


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


def _local_reply(
    store: ChatStore, proposal: Proposal, stop: threading.Event, session: str | None
) -> str:
    if stop.is_set():
        raise InterruptedError("Request cancelled after recognition; no action sent.")
    settings = store.settings()
    if not settings.allow_gear:
        return (
            f"Proposal only ({settings.router}): landing gear {proposal.state}. "
            "No cockpit action was sent. Enable F-15C gear commands in Settings to execute."
        )
    if not settings.dcs_dir.strip():
        raise ValueError("Configure the DCS Saved Games profile before enabling gear actions.")
    if session is None:
        raise ValueError("Live gear permission changed during recognition; submit a new request.")
    result = set_gear(Path(settings.dcs_dir), proposal.state, True, stop, expected_session=session)
    if result["confirmed"]:
        return f"F-15C landing gear {proposal.state}: {result['reason']}."
    return (
        f"F-15C gear {proposal.state} NOT confirmed: {result['reason']}. "
        "No automatic retry; check the cockpit."
    )


def respond(  # noqa: PLR0911, PLR0912 - separate catalogue, local model and cloud dispatch
    store: ChatStore, chat: str, text: str, stop: threading.Event, api_key: str = ""
) -> str:
    if stop.is_set():
        raise InterruptedError("Request cancelled.")
    settings = store.settings()
    router = settings.router
    dialogue_reply = command_dialogue.handle(store, chat, text, stop)
    if dialogue_reply is not None:
        return dialogue_reply
    try:
        command_reply = try_reply(settings, text, stop)
    except InvalidInputError:
        if router != "needle":
            raise
        command_reply = None
    if command_reply is not None:
        return command_reply
    if router == "needle" and not deterministic_proposal(text):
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
            review=lambda intent, aircraft, session, uncertain: command_dialogue.review(
                store, chat, intent, aircraft, session, uncertain
            ),
            full_catalogue=True,
        )
        if interpreted is not None:
            return interpreted
    session = None
    if router != "relay" and settings.allow_gear and deterministic_proposal(text):
        if not settings.dcs_dir.strip():
            raise ValueError("Configure the DCS Saved Games profile before enabling gear actions.")
        session = live_session(Path(settings.dcs_dir), "F-15C")
    proposal = None
    if router == "deterministic":
        proposal = deterministic_proposal(text)
    elif router == "needle":
        try:
            proposal = needle_proposal(text)
        except (ImportError, ValueError, RuntimeError, OSError, AttributeError, TypeError):
            proposal = None
    if proposal:
        return _local_reply(store, proposal, stop, session)
    if stop.is_set():
        raise InterruptedError("Request cancelled.")
    if router == "needle" and settings.dcs_dir and not api_key.strip():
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
