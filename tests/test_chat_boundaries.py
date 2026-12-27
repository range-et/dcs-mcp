# SPDX-License-Identifier: GPL-3.0-or-later
"""Cancellation, replay, protocol and CLI failure boundaries without live services."""

import json
import runpy
import sqlite3
import sys
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import chat_backend as backend
from dcsctl.adapters import chat_cli, chat_ui, native_commands
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


def test_cancel_during_relay_cleans_pending_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    stop = threading.Event()
    store.save_settings(ChatSettings(router="relay"))

    def receive(_: str) -> None:
        stop.set()

    monkeypatch.setattr(store, "receive", receive)
    with pytest.raises(InterruptedError):
        backend.respond(store, store.new_chat(), "hello", stop)
    assert store.pending() == []


def test_native_empty_oversized_and_old_response(tmp_path: Path) -> None:
    mailbox = backend.NativeMailbox(tmp_path)
    assert mailbox.read() is None
    mailbox.folder.mkdir(parents=True)
    request = mailbox.folder / "native-request.txt"
    for data in (b"x" * 4067, b"100-1\n "):
        request.write_bytes(data)
        with pytest.raises(ValueError, match=r"size limit|empty"):
            mailbox.read()
    request.write_bytes(b"100-1\nhello")
    (mailbox.folder / "native-response.txt").write_bytes(b"100-1\nalready answered")
    assert mailbox.read() is None
    request.write_bytes(b"100-2\nnew question")
    assert mailbox.read() == ("100-2", "new question")
    with pytest.raises(ValueError, match="reply ID"):
        mailbox.write("bad\nID", "text")
    with closing(sqlite3.connect(mailbox.folder / "native-consumed.sqlite3")) as db, db:
        db.executemany("INSERT INTO consumed VALUES(?)", [(f"99-{i}",) for i in range(9998)])
    request.write_bytes(b"100-3\noverflow")
    assert mailbox.read() == ("100-3", "overflow")
    # Pruning retains newest entries (100-3 still cannot be replayed) and keeps table bounded.
    assert mailbox.read() is None
    with closing(sqlite3.connect(mailbox.folder / "native-consumed.sqlite3")) as db:
        assert db.execute("SELECT count(*) FROM consumed").fetchone()[0] == 5001


def test_history_limit_is_enforced(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    for _ in range(100):
        store.new_chat()
    with pytest.raises(ValueError, match="100 chats"):
        store.new_chat()


def test_cli_open_export_and_entrypoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[Path | None] = []
    monkeypatch.setattr(chat_ui, "launch", lambda _store, profile: opened.append(profile))
    assert chat_cli.main(["--home", str(tmp_path), "open", "--dcs-dir", str(tmp_path)]) == 0
    assert opened == [tmp_path]
    monkeypatch.setattr(
        native_commands, "catalogue", lambda *_: [native_commands.Binding("d1", "Test", "Panel")]
    )
    monkeypatch.setattr("dcsctl.adapters.catalog_actions.catalogue", lambda *_: {"controls": []})
    monkeypatch.setattr(native_commands, "jester_catalogue", lambda *_: [])
    for aircraft in ("F-15C", "P-51D", "F-14B"):
        assert (
            chat_cli.main(
                [
                    "--home",
                    str(tmp_path),
                    "commands",
                    "--dcs-dir",
                    str(tmp_path),
                    "--aircraft",
                    aircraft,
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["controls"] is not None
    output = tmp_path / "catalog.json"

    def unavailable(*_a: Any) -> list[native_commands.Binding]:
        raise InvalidInputError("bridge offline")

    monkeypatch.setattr(native_commands, "catalogue", unavailable)
    chat_cli._export_commands(tmp_path, "P-51D", output)
    capsys.readouterr()
    assert json.loads(output.read_text())["native_unavailable"] == "bridge offline"
    monkeypatch.setattr(
        "dcsctl.adapters.dcs_tools.dump_controls",
        lambda _dir, ac, dest=None: {"aircraft": ac, "total": 2, "bound_total": 1, "controls": []},
    )
    assert (
        chat_cli.main(
            ["--home", str(tmp_path), "dump", "--dcs-dir", str(tmp_path), "--aircraft", "F-14B"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["aircraft"] == "F-14B"
    dump_out = tmp_path / "dump.json"
    assert (
        chat_cli.main(
            [
                "--home",
                str(tmp_path),
                "dump",
                "--dcs-dir",
                str(tmp_path),
                "--aircraft",
                "F-14B",
                "--output",
                str(dump_out),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["written"] == str(dump_out)
    monkeypatch.setattr(
        "dcsctl.adapters.dcs_tools.list_workflows",
        lambda _dir, ac="": {"aircraft": ac or "all", "total": 5, "workflows": []},
    )
    monkeypatch.setattr(
        "dcsctl.adapters.dcs_tools.get_workflow",
        lambda _dir, wf, ac="": {"aircraft": ac or "F-15C", "workflow_id": wf, "steps": []},
    )
    assert (
        chat_cli.main(
            [
                "--home",
                str(tmp_path),
                "workflows",
                "--dcs-dir",
                str(tmp_path),
                "--aircraft",
                "F-15C",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["total"] == 5
    assert (
        chat_cli.main(
            [
                "--home",
                str(tmp_path),
                "workflows",
                "--dcs-dir",
                str(tmp_path),
                "--aircraft",
                "F-15C",
                "--workflow",
                "radar_lock",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["workflow_id"] == "radar_lock"
    monkeypatch.setattr("sys.argv", ["dcs-chat", "--home", str(tmp_path), "pending"])
    monkeypatch.delitem(sys.modules, "dcsctl.adapters.chat_cli")
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("dcsctl.adapters.chat_cli", run_name="__main__")
    assert exit_info.value.code == 0


def test_cli_native_install_guards_and_oversize_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = [
        "--home",
        str(tmp_path / "home"),
        "native-install",
        "--dcs-dir",
        str(tmp_path / "profile"),
    ]
    monkeypatch.setattr("sys.platform", "linux")
    assert chat_cli.main(argv) == 1
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.running_dcs", lambda: ("running",))
    assert chat_cli.main(argv) == 1
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.running_dcs", lambda: ())
    assert chat_cli.main(argv) == 1
    (tmp_path / "profile").mkdir()
    monkeypatch.setattr(
        "dcsctl.adapters.hook_install.change", lambda *_a, **_k: {"installed": True}
    )
    assert chat_cli.main(argv) == 0
    argv[2] = "native-uninstall"
    assert chat_cli.main(argv) == 0
    reply = tmp_path / "large.txt"
    reply.write_bytes(b"x" * 32001)
    assert (
        chat_cli.main(["--home", str(tmp_path / "home"), "reply", "id", "--file", str(reply)]) == 1
    )
