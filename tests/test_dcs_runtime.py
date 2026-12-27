# SPDX-License-Identifier: GPL-3.0-or-later
"""Bridge hook install/restore and launch arguments; no DCS process is started."""

import json
import re
from pathlib import Path

import pytest

from dcsctl.adapters import dcs_runtime, transactions
from dcsctl.cli import main
from dcsctl.core.errors import InvalidInputError, NotFoundError

HOOKS = Path("Scripts") / "Hooks"


@pytest.mark.parametrize("failure", [FileNotFoundError, PermissionError])
def test_status_read_survives_publish_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[OSError]
) -> None:
    calls = 0

    def read(_path: Path, *, encoding: str) -> str:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise failure("publishing")
        return "session=new-session\nrequest_seq=7\n"

    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.sleep", lambda _: None)
    assert dcs_runtime.bridge_status(tmp_path) == {"session": "new-session", "request_seq": "7"}
    assert calls == 3


@pytest.fixture(autouse=True)
def closed_dcs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transactions, "running_dcs", lambda: ())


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
    backups = list((tmp_path / "dcsctl/backups/hook-install").glob("[0-9a-f]*.bin"))
    assert [b.read_text(encoding="utf-8") for b in backups] == ["-- someone else's hook\n"]
    assert dcs_runtime.HOOK_MARKER in foreign.read_text(encoding="utf-8")

    (tmp_path / "dcsctl" / "request.txt").write_text("quit\n", encoding="utf-8")
    dcs_runtime.uninstall_bridge(tmp_path)
    assert foreign.read_text() == "-- someone else's hook\n"
    assert (tmp_path / "dcsctl" / "request.txt").exists()  # runtime evidence retained
    assert other.read_text(encoding="utf-8") == "-- unrelated\n"
    assert backups[0].exists()  # the user's file stays available for restore


def test_uninstall_refuses_a_hook_it_did_not_install(tmp_path: Path) -> None:
    (tmp_path / HOOKS).mkdir(parents=True)
    (tmp_path / HOOKS / dcs_runtime.HOOK_NAME).write_text("-- foreign\n", encoding="utf-8")
    with pytest.raises(InvalidInputError):
        dcs_runtime.uninstall_bridge(tmp_path)


def test_mission_presets_require_installed_file(tmp_path: Path) -> None:
    install = fake_install(tmp_path)
    with pytest.raises(InvalidInputError, match="Unknown"):
        dcs_runtime.preset_mission(install, "../unknown")
    for name, relative in dcs_runtime.MISSION_PRESETS.items():
        with pytest.raises(NotFoundError, match="not installed"):
            dcs_runtime.preset_mission(install, name)
        path = tmp_path / "Mods/aircraft" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic test only")
        assert dcs_runtime.preset_mission(install, name) == path


def test_events_record_utc_separately_from_elapsed_time() -> None:
    from datetime import datetime  # noqa: PLC0415

    event = dcs_runtime.SessionEvent(t=1.2, event="test")
    offset = datetime.fromisoformat(event.utc).utcoffset()
    assert offset is not None
    assert offset.total_seconds() == 0
    assert event.t == 1.2


def test_hook_never_evaluates_request_text() -> None:
    source = (Path(dcs_runtime.__file__).parent.parent / "lua" / dcs_runtime.HOOK_NAME).read_text(
        encoding="utf-8"
    )
    assert source.count("require(") == 3
    assert "require('Input.Data')" in source
    assert "require('Input.ProfileDatabase')" in source
    assert "require('terrain')" in source
    for unsafe in ("loadstring", "dostring", "dofile", "loadfile", "os.execute"):
        assert not re.search(rf"\b{re.escape(unsafe)}\b", source), unsafe


@pytest.mark.parametrize("error", [FileNotFoundError, PermissionError])
def test_status_timestamp_retries_publication_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[OSError]
) -> None:
    original = Path.stat
    calls = 0

    def stat(path: Path, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise error("replacement in progress")
        return original(tmp_path)

    monkeypatch.setattr(Path, "stat", stat)
    assert dcs_runtime.status_mtime_ns(tmp_path) > 0
    assert calls == 3

    def missing(path: Path, **kwargs: object) -> object:
        raise error("offline")

    monkeypatch.setattr(Path, "stat", missing)
    with pytest.raises(InvalidInputError, match="timestamp unavailable"):
        dcs_runtime.status_mtime_ns(tmp_path)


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


def test_describe_install_falls_back_to_bin_and_tolerates_a_bad_config(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        dcs_runtime.describe_install(tmp_path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "DCS.exe").write_bytes(b"")
    (tmp_path / "autoupdate.cfg").write_text("{not json", encoding="utf-8")
    found = dcs_runtime.describe_install(tmp_path)
    assert found.executable == str(tmp_path / "bin" / "DCS.exe")
    assert (found.version, found.modules) == (None, ())


def fake_install(tmp_path: Path) -> dcs_runtime.DcsInstall:
    return dcs_runtime.DcsInstall(
        path=str(tmp_path), executable="DCS.exe", version="2.9.30.28738", modules=("F-15C",)
    )


def test_dcs_status_reports_install_processes_log_and_bridge(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: fake_install(tmp_path))
    monkeypatch.setattr(dcs_runtime, "running_dcs", lambda: ())
    (tmp_path / "Logs").mkdir()
    (tmp_path / "Logs" / "dcs.log").write_text(
        "x INFO    APP (Main): MissionSpawn:spawnLocalPlayer 1,F-15C\n=== Log closed.\n",
        encoding="utf-8",
    )
    (tmp_path / "dcsctl").mkdir()
    (tmp_path / "dcsctl" / "status.txt").write_text("phase=menu\n", encoding="utf-8")
    assert main(["dcs", "status", "--dcs-dir", str(tmp_path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result["install"]["version"] == "2.9.30.28738"
    assert result["processes"] == []
    assert (result["log"]["phase"], result["log"]["player_aircraft"]) == ("exited", "F-15C")
    assert result["bridge"] == {"phase": "menu"}
    assert main(["dcs", "status", "--dcs-dir", str(tmp_path / "missing")]) == 0
    assert "last log phase: not_started" in capsys.readouterr().out


def test_dcs_session_cli_passes_limits_and_prints_events(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dcs_runtime.SessionLimits] = []

    def fake_run(
        install: dcs_runtime.DcsInstall,
        dcs_dir: Path,
        mission: Path,
        shots: Path | None,
        limits: dcs_runtime.SessionLimits,
    ) -> list[dcs_runtime.SessionEvent]:
        seen.append(limits)
        return [
            dcs_runtime.SessionEvent(t=1, event="flying"),
            dcs_runtime.SessionEvent(t=1.5, event="exited", detail="log phase exited"),
        ]

    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: fake_install(tmp_path))
    monkeypatch.setattr(dcs_runtime, "run_session", fake_run)
    argv = ["dcs", "session", "--dcs-dir", str(tmp_path), "--mission", "m.miz", "--hold", "7"]
    assert main(argv) == 0
    assert "1.5s exited: log phase exited" in capsys.readouterr().out
    assert seen == [dcs_runtime.SessionLimits(hold=7.0)]


@pytest.mark.parametrize(
    ("phases", "paused", "success"),
    [
        (["timeout", "exited"], False, False),
        (["flying", "still running"], False, False),
        (["still paused", "exited"], False, False),
        (["left paused", "exited"], True, True),
        (["flying", "dcs-bios tcp failed", "exited"], False, True),
    ],
)
def test_session_cli_reports_lifecycle_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    phases: list[str],
    paused: bool,
    success: bool,
) -> None:
    monkeypatch.setattr("dcsctl.cli.capabilities.require", lambda *_: None)
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: fake_install(tmp_path))
    monkeypatch.setattr(
        dcs_runtime,
        "run_session",
        lambda *_: [
            dcs_runtime.SessionEvent(t=float(i), event=phase) for i, phase in enumerate(phases)
        ],
    )
    args = ["dcs", "session", "--mission", "test.miz", "--dcs-dir", str(tmp_path), "--json"]
    if paused:
        args.append("--no-unpause")
    code = main(args)
    result = json.loads(capsys.readouterr().out)
    assert (code == 0) is success
    assert result["ok"] is success
    if not success:
        assert result["error"]["code"] == "io_error"
        assert len(result["error"]["details"]) == len(phases)


def test_bridge_cli_round_trip_and_missing_dir(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("dcsctl.cli.capabilities.require", lambda *_: None)
    monkeypatch.setattr(dcs_runtime, "running_dcs", lambda: ())
    assert main(["bridge", "install", "--dcs-dir", str(tmp_path)]) == 0
    assert (tmp_path / HOOKS / dcs_runtime.HOOK_NAME).is_file()
    assert main(["bridge", "uninstall", "--dcs-dir", str(tmp_path)]) == 0
    assert not (tmp_path / HOOKS / dcs_runtime.HOOK_NAME).exists()
    assert main(["bridge", "uninstall", "--dcs-dir", str(tmp_path)]) == 0
    assert "removed the hook" in capsys.readouterr().out
    assert main(["bridge", "install", "--dcs-dir", str(tmp_path / "missing")]) == 4


def test_gear_request_binds_session_and_returns_sequence(tmp_path: Path) -> None:
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text(
        "protocol=1\nsession=test-1\nrequest_seq=7\nreal_time=12.5\n"
    )
    with pytest.raises(InvalidInputError, match="session changed"):
        dcs_runtime.send_request(tmp_path, "gear down", expected_session="old-1")
    assert not (folder / "request.txt").exists()
    assert dcs_runtime.send_request(tmp_path, "gear down", expected_session="test-1") == 8
    assert (folder / "request.txt").read_bytes() == b"1 test-1 8 12.500 gear down\n"
    assert (
        dcs_runtime.send_request(tmp_path, "catalog FA-18C_hornet", expected_session="test-1") == 8
    )
    assert (folder / "request.txt").read_bytes() == b"1 test-1 8 12.500 catalog FA-18C_hornet\n"


def test_stage_and_load_mission_validates_and_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.core.errors import IoError  # noqa: PLC0415

    miz = tmp_path / "m.miz"
    miz.write_bytes(b"PK\x03\x04")
    with pytest.raises(InvalidInputError, match=r"Not a \.miz"):
        dcs_runtime.stage_and_load_mission(tmp_path, tmp_path / "bad.txt")
    with pytest.raises(InvalidInputError, match="Invalid stage name"):
        dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="../evil")

    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text(
        "protocol=1\nsession=old-1\nrequest_seq=1\nreal_time=10.0\nphase=simulation\naircraft=F-16C_50\n"
    )
    polls = 0

    def fake_wait(check: object, _timeout: float, _interval: float = 1.0) -> bool:
        nonlocal polls
        assert callable(check)
        assert check() is False
        (folder / "status.txt").write_text(
            "protocol=1\nsession=new-2\nrequest_seq=0\nreal_time=15.0\nphase=simulation\naircraft=FA-18C_hornet\n"
        )
        polls += 1
        return bool(check())

    monkeypatch.setattr(dcs_runtime, "wait_for", fake_wait)
    st = dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="active", timeout=5.0)
    assert polls == 1
    assert st["session"] == "new-2"
    assert st["aircraft"] == "FA-18C_hornet"
    assert (folder / "stage" / "active.miz").is_file()
    assert b"load active\n" in (folder / "request.txt").read_bytes()

    monkeypatch.setattr(dcs_runtime, "wait_for", lambda *_a: False)
    with pytest.raises(IoError, match="Hot-load mission timed out"):
        dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="active", timeout=1.0)

    # Stale rejected: from an earlier request_seq does NOT abort before DCS reads the new load seq;
    # once request_seq >= new seq with rejected:, fast-fail immediately.
    (folder / "status.txt").write_text(
        "protocol=1\nsession=new-2\nrequest_seq=0\nreal_time=15.0\n"
        "phase=simulation\nlast=rejected: stale error\n"
    )
    stale_checked = False

    def fake_wait_reject(chk: object, *_a: object) -> bool:
        nonlocal stale_checked
        assert callable(chk)
        assert chk() is False
        stale_checked = True
        (folder / "status.txt").write_text(
            "protocol=1\nsession=new-2\nrequest_seq=1\nreal_time=15.1\n"
            "phase=simulation\nlast=rejected: load unavailable\n"
        )
        return bool(chk())

    monkeypatch.setattr(dcs_runtime, "wait_for", fake_wait_reject)
    with pytest.raises(IoError, match="Hot-load mission rejected: rejected: load unavailable"):
        dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="active", timeout=1.0)
    assert stale_checked is True

    (folder / "status.txt").write_text("protocol=1\nreal_time=15.0\n")
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.sleep", lambda _s: None)
    monkeypatch.setattr(dcs_runtime, "send_request", lambda *_a, **_k: {})
    monkeypatch.setattr(dcs_runtime, "wait_for", lambda *_a: False)
    with pytest.raises(IoError, match="Hot-load mission timed out"):
        dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="active", timeout=1.0)

    monkeypatch.setattr(
        "dcsctl.adapters.dcs_runtime.shutil.copy2",
        lambda *_a: (_ for _ in ()).throw(OSError("disk full")),
    )
    with pytest.raises(OSError, match="disk full"):
        dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="active", timeout=1.0)


def test_stage_and_load_mission_fast_fails_on_expired_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.core.errors import IoError  # noqa: PLC0415

    folder = tmp_path / "dcsctl"
    folder.mkdir()
    miz = tmp_path / "m.miz"
    miz.write_bytes(b"PK")
    (folder / "status.txt").write_text(
        "seq=5\nprotocol=1\nsession=new-2\nrequest_seq=1\nreal_time=15.1\n"
        "phase=simulation\nlast=rejected: invalid, replayed or expired request\n"
    )
    expired_checked = False

    def fake_wait_expired(chk: object, *_a: object) -> bool:
        nonlocal expired_checked
        assert callable(chk)
        assert chk() is False
        expired_checked = True
        (folder / "request.txt").unlink()
        (folder / "status.txt").write_text(
            "seq=6\nprotocol=1\nsession=new-2\nrequest_seq=1\nreal_time=21.2\n"
            "phase=simulation\nlast=rejected: invalid, replayed or expired request\n"
        )
        return bool(chk())

    monkeypatch.setattr(dcs_runtime, "wait_for", fake_wait_expired)
    with pytest.raises(
        IoError,
        match="Hot-load mission rejected: rejected: invalid, replayed or expired request",
    ):
        dcs_runtime.stage_and_load_mission(tmp_path, miz, stage_name="active", timeout=1.0)
    assert expired_checked is True
