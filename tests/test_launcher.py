# SPDX-License-Identifier: GPL-3.0-or-later
"""joker2 up: preflight, hook install, local model start and the CLI entry, on temp profiles."""

import socket
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import chat_cli, chat_ui, credentials, dcs_runtime, launcher, transactions
from dcsctl.adapters.chat_store import ChatStore, read_settings
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import IoError, NotFoundError


@pytest.fixture(autouse=True)
def closed(monkeypatch: pytest.MonkeyPatch) -> None:
    # The hook installer's lock re-checks for a running DCS; keep tests off the live OS.
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())


def _no_lfm(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: Any, **_k: Any) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", refuse)


def _profile(root: Path) -> Path:
    scripts = root / "Scripts"
    (scripts / "DCS-BIOS").mkdir(parents=True)
    (scripts / "Export.lua").write_text(
        "dofile(lfs.writedir()..[[Scripts\\DCS-BIOS\\BIOS.lua]])\n", encoding="utf-8"
    )
    return root


def _lfm(root: Path) -> Path:
    (root / "b1").mkdir(parents=True)
    (root / "b1" / "llama-server.exe").write_bytes(b"")
    (root / "model.gguf").write_bytes(b"")
    return root


def _by_name(checks: list[launcher.LaunchCheck]) -> dict[str, tuple[str, str]]:
    return {c.name: (c.status, c.detail) for c in checks}


def test_up_installs_both_hooks_then_reports_them_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_lfm(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    profile = _profile(tmp_path / "DCS")
    hooks = profile / "Scripts" / "Hooks"

    def run(*, check_only: bool = False, dcs: bool = False) -> dict[str, tuple[str, str]]:
        return _by_name(
            launcher.preflight(
                tmp_path,
                profile,
                ChatSettings(),
                dcs_running=dcs,
                check_only=check_only,
                lfm_root=tmp_path / "lfm",
            )
        )

    first = run(check_only=True)
    assert first["Joker bridge hook"] == ("fail", "missing; run joker2 up to install it")
    assert run(check_only=True, dcs=True)["Joker bridge hook"] == (
        "fail",
        "missing; close DCS, then run joker2 up again",
    )
    assert not hooks.exists()
    assert run(dcs=True)["Chat panel hook"] == (
        "fail",
        "missing; close DCS, then run joker2 up again",
    )
    assert not hooks.exists()

    installed = run()
    assert installed["DCS profile"] == ("ok", str(profile))
    assert installed["DCS-BIOS"] == ("ok", "installed")
    assert installed["Joker bridge hook"] == ("ok", "installed")
    assert installed["Chat panel hook"] == ("ok", "installed")
    assert installed["OpenRouter key"] == ("ok", "configured (environment)")
    assert (hooks / "dcsctl-hook.lua").read_bytes() == launcher.packaged_hook("bridge")
    assert (hooks / "dcsctl-chat-hook.lua").read_bytes() == launcher.packaged_hook("chat")
    assert run(dcs=True)["Joker bridge hook"] == ("ok", "installed and current")


def test_up_updates_outdated_hook_and_refuses_external_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = _profile(tmp_path)
    assert (
        launcher.ensure_hook(profile, "bridge", dcs_running=False, check_only=False).status == "ok"
    )
    shipped = launcher.packaged_hook("bridge")
    monkeypatch.setattr(launcher, "packaged_hook", lambda _kind: shipped + b"\n-- v2\n")
    updated = launcher.ensure_hook(profile, "bridge", dcs_running=False, check_only=False)
    assert (updated.status, updated.detail) == ("ok", "updated to this version")
    assert launcher.hook_state(profile, "bridge") == "current"

    (profile / "Scripts" / "Hooks" / "dcsctl-hook.lua").write_bytes(b"-- edited by hand\n")
    refused = launcher.ensure_hook(profile, "bridge", dcs_running=False, check_only=False)
    assert refused.status == "fail"
    assert refused.detail.startswith("could not install: ")
    assert (
        profile / "Scripts" / "Hooks" / "dcsctl-hook.lua"
    ).read_bytes() == b"-- edited by hand\n"


def test_preflight_without_profile_bios_key_or_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_lfm(monkeypatch)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    checks = launcher.preflight(
        tmp_path,
        tmp_path / "missing",
        ChatSettings(allow_commands=False),
        dcs_running=False,
        check_only=True,
        lfm_root=tmp_path,
    )
    assert [c.name for c in checks] == [
        "DCS profile",
        "OpenRouter key",
        "Local model (LFM)",
        "Cockpit commands",
        "DCS",
    ]
    found = _by_name(checks)
    assert found["DCS profile"][0] == "fail"
    assert found["OpenRouter key"][0] == "info"
    assert found["Cockpit commands"][0] == "info"
    assert found["DCS"] == ("info", "not running; start a single-player mission")

    credentials.save(tmp_path, "sk-saved")
    (tmp_path / "Scripts" / "DCS-BIOS").mkdir(parents=True)
    (tmp_path / "Scripts" / "Export.lua").write_text("-- no bios here\n", encoding="utf-8")
    found = _by_name(
        launcher.preflight(
            tmp_path,
            tmp_path,
            ChatSettings(allow_commands=True),
            dcs_running=True,
            check_only=True,
            lfm_root=tmp_path,
        )
    )
    assert found["DCS-BIOS"][0] == "fail"
    assert found["OpenRouter key"] == ("ok", "configured (saved)")
    assert found["Cockpit commands"] == ("ok", "enabled")
    assert found["DCS"] == ("info", "running")


def test_hooks_need_a_dcs_bios_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_lfm(monkeypatch)
    saved_games = tmp_path / "Saved Games"
    saved_games.mkdir()
    names = [
        c.name
        for c in launcher.preflight(
            tmp_path,
            saved_games,
            ChatSettings(),
            dcs_running=False,
            check_only=False,
            lfm_root=tmp_path,
        )
    ]
    assert "Joker bridge hook" not in names
    assert "Chat panel hook" not in names
    assert not (saved_games / "Scripts").exists()


def test_dcs_bios_detection_ignores_lua_comments(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    export = profile / "Scripts" / "Export.lua"
    line = "dofile(lfs.writedir()..[[Scripts\\DCS-BIOS\\BIOS.lua]])"
    export.write_text(f"-- {line}\n", encoding="utf-8")
    assert launcher.dcs_bios_installed(profile) is False
    export.write_text(f"--[[\n{line}\n]]\nlocal other = 1\n", encoding="utf-8")
    assert launcher.dcs_bios_installed(profile) is False
    export.write_text(f"--[==[ old ]==]\n{line} -- DCS-BIOS\n", encoding="utf-8")
    assert launcher.dcs_bios_installed(profile) is True


def test_dcs_bios_detection_needs_folder_and_export_line(tmp_path: Path) -> None:
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "Export.lua").write_text("dofile('DCS-BIOS')\n", encoding="utf-8")
    assert launcher.dcs_bios_installed(tmp_path) is False
    (scripts / "Export.lua").unlink()
    (scripts / "DCS-BIOS").mkdir()
    assert launcher.dcs_bios_installed(tmp_path) is False
    assert launcher.dcs_bios_installed(_profile(tmp_path / "p")) is True


def test_local_model_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Open:
        def __enter__(self) -> "Open":
            return self

        def __exit__(self, *_a: object) -> None:
            return None

    monkeypatch.setattr(socket, "create_connection", lambda *_a, **_k: Open())
    assert launcher.lfm_listening() is True
    running = launcher.local_model_check(tmp_path, wanted=True, check_only=False)
    assert (running.status, running.detail) == ("ok", "running on 127.0.0.1:8001")
    idle = launcher.local_model_check(tmp_path, wanted=False, check_only=False)
    assert idle.detail.endswith("choose local interpreter lfm in Settings to use it")

    _no_lfm(monkeypatch)
    assert launcher.lfm_listening() is False
    missing = launcher.local_model_check(tmp_path, wanted=True, check_only=False)
    assert missing.status == "fail"
    assert launcher.local_model_check(tmp_path, wanted=False, check_only=False).status == "info"
    root = _lfm(tmp_path / "lfm")
    assert launcher.local_model_check(root, wanted=False, check_only=False).detail.startswith(
        "installed;"
    )
    assert launcher.local_model_check(root, wanted=True, check_only=True).detail.startswith(
        "installed, not running"
    )

    def no_exe(*_a: Any, **_k: Any) -> None:
        raise FileNotFoundError("llama-server.exe")

    monkeypatch.setattr(subprocess, "Popen", no_exe)
    failed = launcher.local_model_check(root, wanted=True, check_only=False)
    assert (failed.status, failed.detail) == ("fail", "could not start: llama-server.exe")


def test_start_lfm_matches_script_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    class Proc:
        pid = 4242

        def poll(self) -> int | None:
            return None

    def fake(args: list[str], **kwargs: Any) -> Proc:
        seen.update(args=args, **kwargs)
        return Proc()

    answers = iter([False, False, True])
    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(launcher, "lfm_ready", lambda: next(answers))
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    _no_lfm(monkeypatch)
    root = _lfm(tmp_path)
    started = launcher.local_model_check(root, wanted=True, check_only=False)
    assert (started.status, started.detail) == ("ok", f"started (PID 4242); logs in {root}")
    assert seen["args"] == [
        str(root / "b1" / "llama-server.exe"),
        "-m",
        str(root / "model.gguf"),
        *[
            "--alias",
            "lfm",
            "--host",
            "127.0.0.1",
            "--port",
            "8001",
            "--jinja",
            "-c",
            "8192",
            "-ngl",
            "99",
            "--parallel",
            "1",
        ],
    ]
    assert seen["stdin"] == subprocess.DEVNULL
    assert (root / "server.pid").read_text(encoding="utf-8") == "4242"
    assert (root / "server.stdout.log").is_file()
    assert (root / "server.stderr.log").is_file()


def test_start_lfm_reports_early_exit_and_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kills: list[int] = []

    class Crashed:
        pid = 7

        def poll(self) -> int | None:
            return 1

        def kill(self) -> None:
            kills.append(self.pid)

    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: Crashed())
    monkeypatch.setattr(launcher, "lfm_ready", lambda: True)
    _no_lfm(monkeypatch)
    root = _lfm(tmp_path)
    failed = launcher.local_model_check(root, wanted=True, check_only=False)
    assert failed.status == "fail"
    assert failed.detail == (
        f"could not start: server exited with code 1; see {root / 'server.stderr.log'}"
    )
    assert not (root / "server.pid").exists()
    assert kills == []
    with pytest.raises(OSError, match=r"did not answer within 0 s"):
        launcher.start_lfm(root / "b1" / "llama-server.exe", root / "model.gguf", root, timeout=0)
    assert kills == [7]
    assert not (root / "server.pid").exists()


def test_read_settings_relative_home_and_interrupted_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    ChatStore(Path("data")).save_settings(ChatSettings(dcs_dir="C:/Profile"))
    assert read_settings(Path("data")).dcs_dir == "C:/Profile"
    partial = tmp_path / "partial"
    partial.mkdir()
    with closing(sqlite3.connect(partial / "chat.sqlite3")) as db:
        db.execute("CREATE TABLE chats(id TEXT PRIMARY KEY)")
    assert read_settings(partial) == ChatSettings()
    with closing(sqlite3.connect(partial / "chat.sqlite3")) as db:
        db.execute("CREATE TABLE settings(id INTEGER PRIMARY KEY)")
    with pytest.raises(sqlite3.OperationalError, match="no such column"):
        read_settings(partial)


def test_lfm_ready_needs_health_200(monkeypatch: pytest.MonkeyPatch) -> None:
    codes = [503, 200]

    class Health(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(codes.pop(0) if self.path == "/health" else 404)
            self.end_headers()

        def log_message(self, *_a: object) -> None:
            return None

    server = HTTPServer(("127.0.0.1", 0), Health)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(launcher, "LFM_PORT", server.server_address[1])
        assert launcher.lfm_ready() is False
        assert launcher.lfm_ready() is True
    finally:
        server.shutdown()
        server.server_close()


def test_lfm_files_picks_newest_build(tmp_path: Path) -> None:
    for build in ("b100", "b200"):
        (tmp_path / build).mkdir()
        (tmp_path / build / "llama-server.exe").write_bytes(b"")
    assert launcher.lfm_files(tmp_path) is None
    (tmp_path / "m.gguf").write_bytes(b"")
    assert launcher.lfm_files(tmp_path) == (
        tmp_path / "b200" / "llama-server.exe",
        tmp_path / "m.gguf",
    )


def test_profile_and_folder_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert launcher.resolve_profile(tmp_path / "flag", "saved") == tmp_path / "flag"
    assert launcher.resolve_profile(None, "  C:/Games/DCS  ") == Path("C:/Games/DCS")
    monkeypatch.setattr(launcher, "saved_games_dir", lambda: tmp_path / "SG")
    assert launcher.resolve_profile(None, " ") == tmp_path / "SG" / "DCS"

    def unknown() -> Path:
        raise NotFoundError("no Saved Games")

    monkeypatch.setattr(launcher, "saved_games_dir", unknown)
    assert launcher.resolve_profile(None, "") == Path.home() / "Saved Games" / "DCS"

    monkeypatch.delenv("LFM_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert launcher.default_lfm_root() == tmp_path / "dcsctl" / "lfm"
    monkeypatch.setenv("LOCALAPPDATA", "")
    assert launcher.default_lfm_root() == Path.home() / "AppData" / "Local" / "dcsctl" / "lfm"
    monkeypatch.setenv("LFM_ROOT", str(tmp_path / "custom_lfm"))
    assert launcher.default_lfm_root() == tmp_path / "custom_lfm"


def test_dcs_running_treats_unknown_as_running(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dcs_runtime, "running_dcs", lambda: ())
    assert launcher.dcs_running() is False
    monkeypatch.setattr(
        dcs_runtime, "running_dcs", lambda: (dcs_runtime.DcsProcess(pid=1, command_line=""),)
    )
    assert launcher.dcs_running() is True
    for error in (IoError("cim"), subprocess.TimeoutExpired("powershell", 30), ValueError("json")):

        def fail(exc: Exception = error) -> tuple[dcs_runtime.DcsProcess, ...]:
            raise exc

        monkeypatch.setattr(dcs_runtime, "running_dcs", fail)
        assert launcher.dcs_running() is True


def test_format_report_counts_failures() -> None:
    ok = launcher.LaunchCheck(name="A", status="ok", detail="fine")
    note = launcher.LaunchCheck(name="B", status="info", detail="optional")
    bad = launcher.LaunchCheck(name="C", status="fail", detail="broken")
    assert launcher.format_report([ok, note]) == "[ok] A: fine\n[--] B: optional\nReady."
    assert launcher.format_report([bad, ok, bad]) == (
        "[!!] C: broken\n[ok] A: fine\n[!!] C: broken\n2 problem(s) need attention."
    )


def test_cli_up_checks_then_opens_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_lfm(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    monkeypatch.setattr(launcher, "dcs_running", lambda: False)
    monkeypatch.setattr(launcher, "default_lfm_root", lambda: tmp_path / "lfm")
    opened: list[Path | None] = []
    monkeypatch.setattr(chat_ui, "launch", lambda _store, profile: opened.append(profile))
    home = tmp_path / "home"
    profile = _profile(tmp_path / "DCS")

    missing = ["--home", str(home), "up", "--check", "--dcs-dir", str(tmp_path / "nope")]
    assert chat_cli.main(missing) == 1
    assert "1 problem(s) need attention." in capsys.readouterr().out
    assert not home.exists()
    assert read_settings(ChatStore(tmp_path / "fresh").path.parent) == ChatSettings()

    ChatStore(home).save_settings(ChatSettings(dcs_dir=str(profile)))
    assert chat_cli.main(["--home", str(home), "up"]) == 0
    assert opened == [profile]
    assert "Ready." in capsys.readouterr().out
    assert chat_cli.main(["--home", str(home), "up", "--check"]) == 0
    assert opened == [profile]
    typo = ["--home", str(home), "up", "--dcs-dir", str(tmp_path / "typo")]
    assert chat_cli.main(typo) == 0
    assert opened == [profile, None]
    assert read_settings(home).dcs_dir == str(profile)
