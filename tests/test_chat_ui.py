# SPDX-License-Identifier: GPL-3.0-or-later
"""Controller workflows with mocked widgets; live Tk layout is checked separately."""

import tkinter as tk
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import cast
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import chat_ui
from dcsctl.adapters.chat_backend import NativeMailbox
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings


def test_ready_status_distinguishes_local_and_cloud(window: chat_ui.ChatWindow) -> None:
    window.store.save_settings(ChatSettings(router="catalogue", backend="openrouter"))
    assert "set OPENROUTER_API_KEY" in window._ready_status()
    window.api_key = "test-key"
    assert "OpenRouter ready" in window._ready_status()
    window.store.save_settings(ChatSettings(router="relay", backend="relay"))
    assert "supervised relay" in window._ready_status()


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> chat_ui.ChatWindow:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(chat_ui, "prepare_taskbar", MagicMock())
    monkeypatch.setattr(chat_ui, "set_window_icon", MagicMock())
    for name in ("Tk", "Toplevel", "StringVar", "Listbox", "Canvas"):
        monkeypatch.setattr(tk, name, MagicMock())
    monkeypatch.setattr(tk, "StringVar", lambda **_kwargs: MagicMock())
    monkeypatch.setattr(tk, "BooleanVar", lambda **_kwargs: MagicMock(get=lambda: False))
    for name in (
        "Frame",
        "LabelFrame",
        "Button",
        "Label",
        "Entry",
        "Combobox",
        "Checkbutton",
        "Scrollbar",
        "Style",
    ):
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
    window._poll()
    window.progress_message = "Running get_workflow…"
    window._poll()
    assert window.progress_message == "Running get_workflow…"
    task.set_result("native reply")
    window._poll()
    assert (window.mailbox.folder / "native-response.txt").read_text() == "123-456\nnative reply"
    assert window.active == active
    assert window.jobs == []


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_settings_key_is_persisted_separately_from_chat(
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
    values = iter(
        [
            "openrouter",
            "relay",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            "ptt",
            "af_heart",
            "F8",
            "base.en",
            "auto",
            "intercom",
            "1.0",
            "1.2",
            "",
            "18",
            "12",
            "Joy0:Btn30",
            "Joy0:Btn29",
        ]
    )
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
    assert "test-session-secret" in (window.store.path.parent / "providers.json").read_text()
    if native:
        assert window.mailbox is not None
        assert window.mailbox.read() is None  # Saving settings must not resend a consumed request.
    window._close()
    assert window.api_key == ""


def test_settings_rejects_mistyped_ptt_binding(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.store.save_settings(ChatSettings(voice_ptt_key="Joy0:Btn24"))
    values = iter(
        [
            "openrouter",
            "catalogue",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            "ptt",
            "af_heart",
            "Joy0:btn24",
            "base.en",
            "auto",
            "intercom",
            "1.0",
            "1.2",
            "",
            "18",
            "12",
            "Joy0:Btn30",
            "Joy0:Btn29",
        ]
    )
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kwargs: MagicMock(get=MagicMock(return_value=next(values)))
    )
    entries = [MagicMock() for _ in range(3)]
    for entry, text in zip(entries, ["openrouter/free", "", ""], strict=True):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
    button = MagicMock()
    monkeypatch.setattr(ttk, "Button", button)
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        messagebox, "showerror", lambda title, msg, **_kw: errors.append((title, msg))
    )
    window._settings()
    save = button.call_args.kwargs["command"]
    save()
    assert errors
    assert "Unsupported PTT binding" in errors[0][1]
    assert window.store.settings().voice_ptt_key == "Joy0:Btn24"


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


def test_legacy_openrouter_status(window: chat_ui.ChatWindow) -> None:
    window.store.save_settings(ChatSettings(router="relay", backend="openrouter"))
    assert "supervised relay" in window._ready_status()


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
    window._set_progress("Running search_bindings…")
    window._poll()
    window.status.set.assert_called_with("Pending · Running search_bindings…")  # type: ignore[attr-defined]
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


def test_lfm_ready_status(window: chat_ui.ChatWindow) -> None:
    window.store.save_settings(
        ChatSettings.model_validate({"router": "deterministic", "local_interpreter": "lfm"})
    )
    assert "LFM" in window._ready_status()
    assert "Needle" not in window._ready_status()


def test_completion_applies_only_to_current_chat_and_tab(window: chat_ui.ChatWindow) -> None:
    entry = MagicMock()
    entry.get.return_value = "/fl"
    window.entry = entry
    task: Future[str] = Future()
    pool = MagicMock()
    pool.submit.return_value = task
    window.pool = pool
    window._poll_completion()
    window._poll_completion()
    assert pool.submit.call_count == 1
    task.set_result("/flaps")
    window._poll_completion()
    assert window.suggestions == ("/flaps",)
    window._complete_entry(MagicMock())
    entry.insert.assert_called_once_with(0, "/flaps")
    entry.get.return_value = "unrelated"
    window._complete_entry(MagicMock())
    entry.insert.assert_called_once()
    stale: Future[str] = Future()
    stale.set_result("/old")
    window.completion_job, window.completion_source = stale, "another-chat"
    entry.get.return_value = ""
    window._poll_completion()
    assert not tuple(window.suggestions)


def test_completion_failure_and_native_mailbox(
    window: chat_ui.ChatWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import command_completion  # noqa: PLC0415

    monkeypatch.setattr(command_completion, "suggest", lambda *_: ("/gear",))
    assert window._suggest(window.active, "/g") == "/gear"
    window.entry = MagicMock(get=lambda: "")
    bad: Future[str] = Future()
    bad.set_exception(ValueError("no live session"))
    window.completion_job = bad
    window._poll_completion()
    assert getattr(window, "completion_job") is None  # noqa: B009 - re-read mutated state for mypy
    assert window.suggestions == ()
    window.mailbox = NativeMailbox(tmp_path)
    window.mailbox.folder.mkdir(parents=True)
    (window.mailbox.folder / "complete-request.txt").write_text("request one")
    task: Future[str] = Future()
    pool = MagicMock()
    pool.submit.return_value = task
    window.pool = pool
    window._poll_completion()
    task.set_result("response one")
    window._poll_completion()
    assert (window.mailbox.folder / "complete-response.txt").read_text() == "response one"
    assert pool.submit.call_count == 1
    window.store.save_settings(ChatSettings(router="relay", backend="relay"))
    assert "supervised relay" in window._ready_status()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_shared_theme_applied_to_transcript(window: chat_ui.ChatWindow, theme: str) -> None:
    from dcsctl.adapters.ui_tokens import FONT, THEMES  # noqa: PLC0415

    window._apply_theme(theme)
    window._render()
    colors = THEMES[theme]
    cast(MagicMock, window.root.configure).assert_called_with(background=colors["strata-bg"])
    cast(MagicMock, window.transcript.configure).assert_any_call(
        background=colors["strata-bg"],
        foreground=colors["strata-text-primary"],
        insertbackground=colors["strata-text-primary"],
        font=(FONT, 10),
    )
    cast(MagicMock, window.transcript.tag_configure).assert_any_call(
        "user", foreground=colors["strata-info"]
    )


def test_settings_blank_key_preserves_saved_and_clear_removes_it(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import credentials  # noqa: PLC0415

    credentials.save(window.store.path.parent, "persisted-secret")
    window.api_key = credentials.load(window.store.path.parent)
    assert "saved" in window._ready_status()
    values = iter(
        [
            "openrouter",
            "catalogue",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            "ptt",
            "af_heart",
            "F9",
            "tiny.en",
            "auto",
            "intercom",
            "1.0",
            "1.2",
            "",
            "18",
            "12",
            "Joy0:Btn30",
            "Joy0:Btn29",
        ]
    )
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kwargs: MagicMock(get=MagicMock(return_value=next(values)))
    )
    entries = [MagicMock() for _ in range(3)]
    for entry, text in zip(entries, ["openrouter/free", "", ""], strict=True):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
    button = MagicMock()
    monkeypatch.setattr(ttk, "Button", button)
    window._settings()
    clear_cmd = button.call_args_list[-2].kwargs["command"]
    save_cmd = button.call_args_list[-1].kwargs["command"]
    save_cmd()
    assert window.api_key == "persisted-secret"
    clear_cmd()
    assert window.api_key == ""
    assert credentials.load(window.store.path.parent) == ""


def test_confirm_mode_toggle_sidebar_and_settings(
    window: chat_ui.ChatWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert window.store.settings().confirm_destructive is True
    window._toggle_confirm_mode()
    assert window.store.settings().confirm_destructive is False
    window.confirm_label.set.assert_called_with("Guard: Eager")  # type: ignore[attr-defined]
    window.status.set.assert_called_with(  # type: ignore[attr-defined]
        "Guard mode: single-call eager (no repeat required)."
    )
    window._toggle_confirm_mode()
    assert window.store.settings().confirm_destructive is True
    window.confirm_label.set.assert_called_with("Guard: Repeat")  # type: ignore[attr-defined]
    window.status.set.assert_called_with(  # type: ignore[attr-defined]
        "Guard mode: repeat-call (eject x3; fox 2/3, pickle, jettison x2)."
    )

    for target_ask in (False, True):
        values = iter(
            [
                "openrouter",
                "catalogue",
                "none",
                chat_ui.CONFIRM_MODE_LABELS[target_ask],
                "ptt",
                "af_heart",
                "F8",
                "base.en",
                "auto",
                "intercom",
                "1.0",
                "1.2",
                "",
                "18",
                "12",
                "Joy0:Btn30",
                "Joy0:Btn29",
            ]
        )
        monkeypatch.setattr(
            tk,
            "StringVar",
            lambda _v=values, **_kw: MagicMock(get=MagicMock(return_value=next(_v))),
        )
        entries = [MagicMock() for _ in range(3)]
        for entry, text in zip(entries, ["openai/gpt-4.1-mini", "", ""], strict=True):
            entry.get.return_value = text
        monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
        button = MagicMock()
        monkeypatch.setattr(ttk, "Button", button)
        window._settings()
        button.call_args.kwargs["command"]()
        assert window.store.settings().confirm_destructive is target_ask
        expected = "Guard: Repeat" if target_ask else "Guard: Eager"
        window.confirm_label.set.assert_called_with(expected)  # type: ignore[attr-defined]


def test_desktop_reply_does_not_overwrite_native_hud_banner_in_same_poll(
    window: chat_ui.ChatWindow, tmp_path: Path
) -> None:
    window.mailbox = NativeMailbox(tmp_path)
    window.mailbox.folder.mkdir(parents=True, exist_ok=True)
    native_fut: Future[str] = Future()
    native_fut.set_result("Blocked: destructive command.")
    desktop_fut: Future[str] = Future()
    desktop_fut.set_result("Desktop info reply.")
    window.jobs = [(native_fut, window.active, "100-9"), (desktop_fut, window.active, None)]
    window._poll()
    banner = (window.mailbox.folder / "hud-banner.txt").read_text(encoding="utf-8").splitlines()
    assert banner[0] == "100-9"
    assert banner[2] == "error"
    assert "Blocked" in banner[4]


def test_pending_desktop_reply_does_not_publish_hud_after_profile_switch(
    window: chat_ui.ChatWindow, tmp_path: Path
) -> None:
    profile_a = tmp_path / "profile_a"
    profile_b = tmp_path / "profile_b"
    window.mailbox = NativeMailbox(profile_a)
    window.mailbox.folder.mkdir(parents=True, exist_ok=True)
    fut: Future[str] = Future()
    window.pool = MagicMock(submit=MagicMock(return_value=fut))
    window._submit(window.active, "hello from profile a")
    # Switch profile before the desktop reply completes
    window.mailbox = NativeMailbox(profile_b)
    window.mailbox.folder.mkdir(parents=True, exist_ok=True)
    fut.set_result("Reply for profile A.")
    window._poll()
    assert not (profile_b / "dcsctl" / "chat" / "hud-banner.txt").exists()
    assert fut not in window._job_mailboxes

    # Failed store.append still pops future from _job_mailboxes without leaking
    fut2: Future[str] = Future()
    window.pool = MagicMock(submit=MagicMock(return_value=fut2))
    window._submit(window.active, "save fails")
    assert fut2 in window._job_mailboxes
    fut2.set_result("reply")
    window.store.append = MagicMock(side_effect=OSError("locked"))  # type: ignore[method-assign]
    window._poll()
    assert fut2 not in window._job_mailboxes


def test_pending_native_reply_writes_back_to_original_profile_after_switch(
    window: chat_ui.ChatWindow, tmp_path: Path
) -> None:
    profile_a = tmp_path / "nat_a"
    profile_b = tmp_path / "nat_b"
    window.mailbox = NativeMailbox(profile_a)
    window.mailbox.folder.mkdir(parents=True, exist_ok=True)
    fut: Future[str] = Future()
    window.pool = MagicMock(submit=MagicMock(return_value=fut))
    window._submit(window.active, "gear down", native_id="777-1")
    window.mailbox = NativeMailbox(profile_b)
    window.mailbox.folder.mkdir(parents=True, exist_ok=True)
    fut.set_result("Gear down sent.")
    window._poll()
    assert (profile_a / "dcsctl" / "chat" / "native-response.txt").read_text(
        encoding="utf-8"
    ) == "777-1\nGear down sent."
    assert not (profile_a / "dcsctl" / "chat" / "hud-banner.txt").exists()
    assert not (profile_b / "dcsctl" / "chat" / "native-response.txt").exists()

    # Switching A -> B -> A recreates NativeMailbox; resolved path still matches so HUD publishes.
    fut2: Future[str] = Future()
    window.mailbox = NativeMailbox(profile_a)
    window.pool = MagicMock(submit=MagicMock(return_value=fut2))
    window._submit(window.active, "gear up", native_id="777-2")
    window.mailbox = NativeMailbox(profile_b)
    window.mailbox = NativeMailbox(profile_a)
    fut2.set_result("Gear up sent.")
    window._poll()
    assert (profile_a / "dcsctl" / "chat" / "hud-banner.txt").exists()


def test_speak_skips_submission_when_queue_drops_message(window: chat_ui.ChatWindow) -> None:
    window.speech.muted = True
    window.tts_pool = MagicMock()
    window._speak("Ignored while muted", priority="urgent")
    window.tts_pool.submit.assert_not_called()
    assert not window._tts_was_speaking
