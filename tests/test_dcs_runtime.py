# SPDX-License-Identifier: GPL-3.0-or-later
"""Bridge hook install/restore and launch arguments; no DCS process is started."""

import re
from pathlib import Path

import pytest

from dcsctl.adapters import dcs_runtime
from dcsctl.cli import main
from dcsctl.core.errors import InvalidInputError

HOOKS = Path("Scripts") / "Hooks"


def test_install_backs_up_a_foreign_hook_and_uninstall_restores_nothing_else(
    tmp_path: Path,
) -> None:
    hooks = tmp_path / HOOKS
    hooks.mkdir(parents=True)
    foreign = hooks / dcs_runtime.HOOK_NAME
    foreign.write_text("-- someone else's hook\n", encoding="utf-8")
    other = hooks / "other.lua"
    other.write_text("-- unrelated\n", encoding="utf-8")

    dcs_runtime.install_bridge(tmp_path)
    backups = list((tmp_path / "dcsctl" / "backup").iterdir())
    assert [b.read_text(encoding="utf-8") for b in backups] == ["-- someone else's hook\n"]
    assert dcs_runtime.HOOK_MARKER in foreign.read_text(encoding="utf-8")

    dcs_runtime.send_request(tmp_path, "quit")
    dcs_runtime.uninstall_bridge(tmp_path)
    assert not foreign.exists()
    assert not (tmp_path / "dcsctl" / "request.txt").exists()
    assert other.read_text(encoding="utf-8") == "-- unrelated\n"
    assert backups[0].exists()  # the user's file stays available for restore


def test_uninstall_refuses_a_hook_it_did_not_install(tmp_path: Path) -> None:
    (tmp_path / HOOKS).mkdir(parents=True)
    (tmp_path / HOOKS / dcs_runtime.HOOK_NAME).write_text("-- foreign\n", encoding="utf-8")
    with pytest.raises(InvalidInputError):
        dcs_runtime.uninstall_bridge(tmp_path)


def test_hook_never_evaluates_request_text() -> None:
    source = (Path(dcs_runtime.__file__).parent.parent / "lua" / dcs_runtime.HOOK_NAME).read_text(
        encoding="utf-8"
    )
    for unsafe in ("loadstring", "dostring", "dofile", "loadfile", "require", "os.execute"):
        assert not re.search(rf"\b{re.escape(unsafe)}\b", source), unsafe


def test_launch_args_skip_the_launcher_and_validate_the_mission(tmp_path: Path) -> None:
    install = dcs_runtime.DcsInstall(
        path=str(tmp_path), executable=str(tmp_path / "DCS.exe"), version=None, modules=()
    )
    miz = tmp_path / "Free Flight.MIZ"
    miz.write_bytes(b"PK")
    assert dcs_runtime.launch_args(install, None) == [install.executable, "--no-launcher"]
    assert dcs_runtime.launch_args(install, miz) == [
        install.executable,
        "--no-launcher",
        str(miz.resolve()),
    ]
    for bad in (tmp_path / "track.trk", tmp_path / "missing.miz"):
        with pytest.raises(InvalidInputError):
            dcs_runtime.launch_args(install, bad)


def test_bridge_cli_refuses_while_dcs_runs(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    running = (dcs_runtime.DcsProcess(pid=1, command_line="DCS.exe"),)
    monkeypatch.setattr(dcs_runtime, "running_dcs", lambda: running)
    monkeypatch.setattr("sys.platform", "win32")
    assert main(["bridge", "install", "--dcs-dir", str(tmp_path)]) == 3
    assert not (tmp_path / HOOKS).exists()
    capsys.readouterr()
