# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic chat persistence, relay and proposal boundaries; no model downloads."""

import importlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from dcsctl.adapters import chat_backend
from dcsctl.adapters.chat_backend import NativeMailbox, needle_proposal, respond
from dcsctl.adapters.chat_cli import main
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings, deterministic_proposal


def test_history_settings_and_deletion(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.append(chat, "user", "hello")
    for i in range(205):
        store.append(chat, "assistant", str(i))
    store.save_settings(ChatSettings(router="deterministic", dcs_dir="profile"))
    reopened = ChatStore(tmp_path)
    assert len(reopened.messages(chat)) == 200
    assert reopened.chats()[0]["title"] == "hello"
    assert reopened.settings().router == "deterministic"
    assert "key" not in reopened.settings().model_dump()
    ident = reopened.enqueue(chat, "question")
    reopened.delete(chat)
    assert reopened.pending() == []
    with pytest.raises(TimeoutError):
        reopened.receive(ident)


def test_relay_roundtrip_duplicate_and_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.append(chat, "user", "test")
    ident = store.enqueue(chat, "test")
    assert store.receive(ident) is None
    assert store.pending()[0]["context"] == [{"role": "user", "text": "test"}]
    store.reply(ident, "answer")
    assert store.receive(ident) == "answer"
    with pytest.raises(ValueError, match="already answered"):
        store.reply(ident, "duplicate")
    monkeypatch.setattr(time, "time", lambda: 1e15)
    with pytest.raises(TimeoutError):
        store.receive(ident)
    assert store.pending() == []


def test_queue_and_input_bounds(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    with pytest.raises(ValueError, match="8000"):
        store.enqueue(chat, "x" * 8001)
    for _ in range(32):
        store.enqueue(chat, "question")
    with pytest.raises(ValueError, match="full"):
        store.enqueue(chat, "overflow")


@pytest.mark.parametrize(
    "text", ["don't raise landing gear", "gear up and fire", "gear", "gear up?"]
)
def test_routing_ambiguous_text_is_not_action(text: str) -> None:
    assert deterministic_proposal(text) is None


def test_local_proposal_and_cancel(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.save_settings(ChatSettings(router="deterministic"))
    assert "No cockpit action was sent" in respond(store, chat, "gear up", threading.Event())
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        respond(store, chat, "explain radar", stop)
    assert store.pending() == []


def test_concurrent_reply(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    queued = threading.Event()
    original = store.enqueue

    def enqueue(chat: str, text: str) -> str:
        result = original(chat, text)
        queued.set()
        return result

    store.enqueue = enqueue  # type: ignore[method-assign]
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(respond, store, chat, "hello", threading.Event())
        assert queued.wait(3)
        store.reply(store.pending()[0]["id"], "supervisor reply")
        assert task.result(timeout=3) == "supervisor reply"
    assert store.pending() == []


def test_native_mailbox_utf8_and_duplicate(tmp_path: Path) -> None:
    mailbox = NativeMailbox(tmp_path)
    mailbox.folder.mkdir(parents=True)
    request = mailbox.folder / "native-request.txt"
    request.write_bytes("123-456\nBonjour café".encode())
    assert mailbox.read() == ("123-456", "Bonjour café")
    assert mailbox.read() is None
    mailbox.write("123-456", "réponse" * 8000)
    response = (mailbox.folder / "native-response.txt").read_bytes()
    assert len(response) <= 12000
    assert response.decode().startswith("123-456\n")
    assert NativeMailbox(tmp_path).read() is None
    request.write_bytes(b"1\n" + b"x" * 4001)
    with pytest.raises(ValueError, match="size limit"):
        mailbox.read()
    request.write_bytes(b"../bad\nhello")
    with pytest.raises(ValueError, match="ID"):
        mailbox.read()


def test_relay_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = ChatStore(tmp_path)
    ident = store.enqueue(store.new_chat(), "hello")
    assert main(["--home", str(tmp_path), "pending"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["id"] == ident
    reply = tmp_path / "reply.txt"
    reply.write_text("Hello pilot", encoding="utf-8")
    assert main(["--home", str(tmp_path), "reply", ident, "--file", str(reply)]) == 0
    assert store.receive(ident) == "Hello pilot"
    assert main(["--home", str(tmp_path), "reply", ident, "--file", str(reply)]) == 1


def test_native_claim_survives_restart_and_old_request_replay(tmp_path: Path) -> None:
    mailbox = NativeMailbox(tmp_path)
    mailbox.folder.mkdir(parents=True)
    request = mailbox.folder / "native-request.txt"
    request.write_bytes(b"111-1\ngear up")
    assert mailbox.read() == ("111-1", "gear up")
    # Crash before reply: restarting must not execute the uncertain request again.
    assert NativeMailbox(tmp_path).read() is None
    request.write_bytes(b"111-2\ngear down")
    assert NativeMailbox(tmp_path).read() == ("111-2", "gear down")
    # Replacing the mailbox with an earlier consumed ID also must not replay it.
    request.write_bytes(b"111-1\ngear up")
    assert NativeMailbox(tmp_path).read() is None


@pytest.mark.parametrize("confidence", [None, True, float("nan"), float("inf"), 0.7, 0.749, 1.01])
def test_needle_rejects_uncertain_calls(confidence: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    result = {
        "type": "call",
        "success": True,
        "confidence": confidence,
        "function_calls": [{"name": "landing_gear", "arguments": {"state": "up"}}],
    }
    client = SimpleNamespace(complete=lambda _text: result)
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda _name: SimpleNamespace(Cactus=lambda **_kwargs: client),
    )
    assert needle_proposal("gear up") is None


@pytest.mark.parametrize("confidence", [0.75, 0.7976, 0.95])
def test_needle_only_proposes_grounded_call(
    monkeypatch: pytest.MonkeyPatch, confidence: float
) -> None:
    result: dict[str, Any] = {
        "type": "call",
        "success": True,
        "confidence": confidence,
        "function_calls": [{"name": "landing_gear", "arguments": {"state": "down"}}],
        "validation": {"ungrounded": [], "negation": False},
    }
    client = SimpleNamespace(complete=lambda _text: result)
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda _name: SimpleNamespace(Cactus=lambda **_kwargs: client),
    )
    assert needle_proposal("gear down") == deterministic_proposal("gear down")
    assert needle_proposal("gear up") is None
    result["suppressed_calls"] = [{}]
    assert needle_proposal("gear down") is None


def test_needle_normalizes_short_commands_and_skips_other_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []

    def complete(text: str) -> dict[str, Any]:
        prompts.append(text)
        return {
            "type": "call",
            "success": True,
            "confidence": 0.9,
            "function_calls": [{"name": "landing_gear", "arguments": {"state": "up"}}],
        }

    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda _name: SimpleNamespace(Cactus=lambda **_kwargs: SimpleNamespace(complete=complete)),
    )
    assert needle_proposal("  GEAR   UP ") == deterministic_proposal("gear up")
    assert prompts == ["landing gear up"]
    for text in ("don't raise landing gear", "explain gear operation", "gear up and turn left"):
        assert needle_proposal(text) is None
    assert prompts == ["landing gear up"]


def test_needle_local_cloud_and_unavailable_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(router="needle", backend="openrouter"))
    chat = store.new_chat()
    cloud: list[str] = []

    def reply(_store: ChatStore, _chat: str, key: str) -> str:
        cloud.append(key)
        return "Cloud explanation"

    monkeypatch.setattr(chat_backend, "cloud_reply", reply)
    monkeypatch.setattr(chat_backend, "needle_proposal", deterministic_proposal)
    assert "needle" in respond(store, chat, "gear down", threading.Event(), "session-key")
    assert cloud == []
    assert (
        respond(store, chat, "explain radar", threading.Event(), "session-key")
        == "Cloud explanation"
    )
    assert cloud == ["session-key"]

    def unavailable(_text: str) -> None:
        raise ImportError("local model unavailable")

    monkeypatch.setattr(chat_backend, "needle_proposal", unavailable)
    assert respond(store, chat, "gear up", threading.Event(), "session-key") == "Cloud explanation"
    assert cloud == ["session-key", "session-key"]
