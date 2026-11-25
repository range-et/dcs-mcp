# SPDX-License-Identifier: GPL-3.0-or-later
"""Controller workflows with mocked widgets; live Tk layout is checked separately."""

import tkinter as tk
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import chat_ui
from dcsctl.adapters.chat_backend import NativeMailbox
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings


def test_ready_status_distinguishes_local_and_cloud(window: chat_ui.ChatWindow) -> None:
    window.store.save_settings(ChatSettings(router="needle", backend="openrouter"))
    assert window._ready_status() == (
        "Ready · Needle local commands; unclear requests ask for clarification."
    )
    window.api_key = "test-key"
    assert window._ready_status() == "Ready · Needle local commands + OpenRouter fallback."
    window.store.save_settings(ChatSettings(router="needle", backend="relay"))
    assert "ask for clarification" in window._ready_status()


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> chat_ui.ChatWindow:
    monkeypatch.setattr(chat_ui, "prepare_taskbar", MagicMock())
    monkeypatch.setattr(chat_ui, "set_window_icon", MagicMock())
    for name in ("Tk", "Toplevel", "StringVar", "Listbox"):
        monkeypatch.setattr(tk, name, MagicMock())
    monkeypatch.setattr(tk, "BooleanVar", lambda **_kwargs: MagicMock(get=lambda: False))
    for name in ("Frame", "Button", "Label", "Entry", "Combobox", "Checkbutton"):
        monkeypatch.setattr(ttk, name, MagicMock())
    monkeypatch.setattr(scrolledtext, "ScrolledText", MagicMock())
    monkeypatch.setattr(messagebox, "askyesno", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(messagebox, "showerror", MagicMock())
    monkeypatch.setattr(messagebox, "showinfo", MagicMock())
    monkeypatch.setattr(chat_ui, "ThreadPoolExecutor", MagicMock())
    return chat_ui.ChatWindow(ChatStore(tmp_path), None)


def test_send_pending_failure_and_history(window: chat_ui.ChatWindow) -> None:
    entry = MagicMock()
    window.entry = entry
    entry.get.return_value = "hello"
    task: Future[str] = Future()
    pool = MagicMock()
    pool.submit.return_value = task
    window.pool = pool
    chat = window.active
    window._send()
    entry.focus_set.assert_called_once()
    assert window.store.messages(chat) == [{"role": "user", "text": "hello"}]
    window._send()
    assert pool.submit.call_count == 1
    window._delete()
    assert len(window.store.chats()) == 1
    window._new()
    assert window.active != chat
    task.set_exception(RuntimeError("backend unavailable"))
    window._poll()
    assert "backend unavailable" in window.store.messages(chat)[-1]["text"]
    assert window.jobs == []
    window._delete()
    assert window.active == chat
    window._close()
    assert window.stop.is_set()


def test_native_reply_does_not_switch_active_chat(
    window: chat_ui.ChatWindow, tmp_path: Path
) -> None:

    window.mailbox = NativeMailbox(tmp_path)
    window.mailbox.folder.mkdir(parents=True)
    (window.mailbox.folder / "native-request.txt").write_bytes(b"123-456\nhello")
    active = window.active
    task: Future[str] = Future()
    pool = MagicMock()
    pool.submit.return_value = task
    window.pool = pool
    window._poll_native()
    assert window.native_chat != active
    assert window.active == active
    task.set_result("native reply")
    window._poll()
    assert (window.mailbox.folder / "native-response.txt").read_text() == "123-456\nnative reply"
    assert window.active == active
    assert window.jobs == []


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_settings_key_is_not_persisted(
    window: chat_ui.ChatWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    native: bool,
    existing: bool,
) -> None:
    profile = str(tmp_path / "DCS") if native else ""
    if native and existing:
        window.mailbox = NativeMailbox(Path(profile))
        window.mailbox.folder.mkdir(parents=True)
        (window.mailbox.folder / "native-request.txt").write_bytes(b"123-456\nhello")
        assert window.mailbox.read() == ("123-456", "hello")
    values = iter(["openrouter", "relay"])
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kwargs: MagicMock(get=MagicMock(return_value=next(values)))
    )
    entries = [MagicMock() for _ in range(3)]
    for entry, text in zip(
        entries, ["openrouter/free", "test-session-secret", profile], strict=True
    ):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
    button = MagicMock()
    monkeypatch.setattr(ttk, "Button", button)
    window._settings()
    save = button.call_args.kwargs["command"]
    save()
    assert window.api_key == "test-session-secret"
    assert window.store.settings().backend == "openrouter"
    assert b"test-session-secret" not in window.store.path.read_bytes()
    if native:
        assert window.mailbox is not None
        assert window.mailbox.read() is None  # Saving settings must not resend a consumed request.
    window._close()
    assert window.api_key == ""


def test_existing_history_profile_selection_and_desktop_launch(
    window: chat_ui.ChatWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    restored = chat_ui.ChatWindow(window.store, tmp_path)
    assert restored.active in restored.chat_ids
    assert restored.mailbox is not None
    assert restored.store.settings().dcs_dir == str(tmp_path)
    history = MagicMock()
    restored.history = history
    history.curselection.return_value = ()
    restored._select(MagicMock())
    history.curselection.return_value = (0,)
    restored._select(MagicMock())
    assert restored.active == restored.chat_ids[0]
    constructor = MagicMock()
    monkeypatch.setattr(chat_ui, "ChatWindow", constructor)
    chat_ui.launch(restored.store, tmp_path)
    constructor.return_value.root.mainloop.assert_called_once()
    restored._close()


def test_empty_busy_and_failed_submission_leave_draft(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = MagicMock()
    window.entry = entry
    entry.get.return_value = " "
    window._send()
    assert not window.jobs
    entry.get.return_value = "draft"

    def fail(*_args: object) -> None:
        raise OSError("disk unavailable")

    monkeypatch.setattr(window, "_submit", fail)
    window._send()
    entry.delete.assert_not_called()
    window.status.set.assert_called_with("disk unavailable")  # type: ignore[attr-defined]
    monkeypatch.setattr(window.store, "new_chat", fail)
    window._new()
    window.status.set.assert_called_with("disk unavailable")  # type: ignore[attr-defined]


def test_delete_cancel_then_native_history_removal(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = window.active
    monkeypatch.setattr(messagebox, "askyesno", lambda *_a, **_k: False)
    window._delete()
    assert window.active == active
    window.native_chat = active
    monkeypatch.setattr(messagebox, "askyesno", lambda *_a, **_k: True)
    window._delete()
    assert getattr(window, "native_chat") is None  # noqa: B009 - observe post-callback mutation
    assert window.active != active
    assert len(window.store.chats()) == 1


def test_poll_pending_and_reply_storage_failure(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    task: Future[str] = Future()
    window.jobs = [(task, window.active, None)]
    window._poll()
    assert len(window.jobs) == 1
    task.set_result("reply")

    def fail(*_args: object) -> None:
        raise OSError("disk unavailable")

    monkeypatch.setattr(window.store, "append", fail)
    window._poll()
    assert not window.jobs
    window.status.set.assert_called_with("Could not save reply: disk unavailable")  # type: ignore[attr-defined]


def test_native_mailbox_failure_and_existing_conversation(
    window: chat_ui.ChatWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailbox = NativeMailbox(tmp_path)
    window.mailbox = mailbox
    window._poll_native()  # No file yet.
    window.native_chat = window.store.new_chat("Native")
    mailbox.folder.mkdir(parents=True)
    (mailbox.folder / "native-request.txt").write_bytes(b"100-1\nhello")
    window._poll_native()
    assert window.jobs[0][1] == window.native_chat
    window.jobs.clear()

    def fail() -> None:
        raise ValueError("corrupt mailbox")

    monkeypatch.setattr(mailbox, "read", fail)
    window._poll_native()
    window.status.set.assert_called_with("Native mailbox unavailable: corrupt mailbox")  # type: ignore[attr-defined]


def test_settings_block_pending_and_reject_invalid_fields(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    button = MagicMock()
    monkeypatch.setattr(ttk, "Button", button)
    window._settings()
    save = button.call_args.kwargs["command"]
    window.jobs = [(Future(), window.active, "100-1")]
    save()
    messagebox.showinfo.assert_called_once()  # type: ignore[attr-defined]
    window.jobs.clear()
    save()
    messagebox.showerror.assert_called_once()  # type: ignore[attr-defined]
    assert window.api_key == ""
