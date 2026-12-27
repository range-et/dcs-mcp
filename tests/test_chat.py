# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic chat persistence, relay and mailbox boundaries; no model downloads."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from dcsctl.adapters.chat_backend import NativeMailbox, respond
from dcsctl.adapters.chat_cli import main
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.credentials import NoRedirect
from dcsctl.core.chat import ChatSettings


def test_history_settings_and_deletion(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.append(chat, "user", "hello")
    for i in range(205):
        store.append(chat, "assistant", str(i))
    store.save_settings(
        ChatSettings.model_validate(
            {"router": "deterministic", "local_interpreter": "needle", "dcs_dir": "profile"}
        )
    )
    reopened = ChatStore(tmp_path)
    assert len(reopened.messages(chat)) == 200
    assert reopened.chats()[0]["title"] == "hello"
    assert reopened.settings().router == "catalogue"
    assert reopened.settings().local_interpreter == "none"
    assert "key" not in reopened.settings().model_dump()
    assert NoRedirect().redirect_request(None, None, 302, "", None, "https://other.test") is None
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


def test_cancel_before_dispatch(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        respond(store, chat, "explain radar", stop)
    assert store.pending() == []


def test_concurrent_reply(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(router="relay"))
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
    assert NativeMailbox(tmp_path).read() is None
    request.write_bytes(b"111-2\ngear down")
    assert NativeMailbox(tmp_path).read() == ("111-2", "gear down")
    request.write_bytes(b"111-1\ngear up")
    assert NativeMailbox(tmp_path).read() is None
