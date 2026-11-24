# SPDX-License-Identifier: GPL-3.0-or-later
"""The bounded session against a scripted fake DCS: real request/status files, fake clock."""

import json
from pathlib import Path

import pytest

from dcsctl.adapters import dcs_runtime as rt
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError, IoError, NotFoundError


@pytest.mark.parametrize("screenshot", [False, True])
def test_hook_failure_keeps_launch_and_cleanup_history(
    fake: "FakeDcs", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, screenshot: bool
) -> None:
    def failed(*args: object) -> None:
        raise InvalidInputError("stale hook")

    monkeypatch.setattr(rt, "game_screenshot" if screenshot else "send_request", failed)
    with pytest.raises(InvalidInputError, match="stale hook") as caught:
        rt.run_session(
            install(tmp_path),
            tmp_path,
            mission(tmp_path),
            tmp_path / "shots" if screenshot else None,
            rt.SessionLimits(exit_timeout=1),
        )
    recorded = [json.loads(detail) for detail in caught.value.details]
    assert recorded[0]["event"] == "launched"
    assert recorded[-1]["event"] == "exited"
    assert all(event["utc"] for event in recorded)
    assert fake.pids == []


MIZ_LINES = [
    'APP (Main): Command line: "DCS.exe" --no-launcher "x.miz"',
    "ASYNCNET (1): Login success.",
    "Dispatcher (Main): loadMission x.miz",
    "APP (Main): MissionSpawn:spawnLocalPlayer 1,F-15C",
    "Dispatcher (Main): loadMission Done: Control passed to the player",
]


class FakeDcs:
    """Advances on every sleep: consumes bridge requests the way the hook does."""

    def __init__(self, dcs_dir: Path, log_lines: list[str], honours_quit: bool = True) -> None:
        self.dcs_dir, self.log_lines, self.honours_quit = dcs_dir, log_lines, honours_quit
        self.now = 0.0
        self.pids: list[int] = []
        self.closed: list[int] = []
        (dcs_dir / "Logs").mkdir(parents=True)
        (dcs_dir / "dcsctl").mkdir()

    def status(self, **fields: str) -> None:
        fields = {
            "protocol": "1",
            "session": "fake-1",
            "request_seq": "0",
            "real_time": str(self.now),
            **fields,
        }
        text = "".join(f"{k}={v}\n" for k, v in fields.items())
        (self.dcs_dir / "dcsctl" / "status.txt").write_text(text, encoding="utf-8")

    def launch(self, install: rt.DcsInstall, mission: Path | None) -> int:
        self.pids = [4242]
        log = "\n".join(f"2026-11-13 06:00:00.000 INFO    {line}" for line in self.log_lines)
        (self.dcs_dir / "Logs" / "dcs.log").write_text(log + "\n", encoding="utf-8")
        self.status(phase="simulation", paused="true", model_time="0.0")
        return 4242

    def exit(self) -> None:
        self.pids = []
        with (self.dcs_dir / "Logs" / "dcs.log").open("a", encoding="utf-8") as log:
            log.write("=== Log closed.\n")

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        request = self.dcs_dir / "dcsctl" / "request.txt"
        if not request.exists():
            return
        line = request.read_text(encoding="utf-8").strip().split(" ", 4)[4]
        request.unlink()
        if line == "unpause":
            self.status(phase="simulation", paused="false", model_time="12.5", last="unpause")
        elif line == "quit" and self.honours_quit:
            self.exit()

    def window_close(self, pid: int) -> None:
        self.closed.append(pid)
        self.exit()


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeDcs:
    dcs = FakeDcs(tmp_path, MIZ_LINES)
    (tmp_path / "Scripts" / "Hooks").mkdir(parents=True)
    (tmp_path / "Scripts" / "Hooks" / rt.HOOK_NAME).write_text("--", encoding="utf-8")
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.monotonic", lambda: dcs.now)
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.sleep", dcs.sleep)
    monkeypatch.setattr(rt, "launch", dcs.launch)
    monkeypatch.setattr(
        rt, "running_dcs", lambda: tuple(rt.DcsProcess(pid=p, command_line="") for p in dcs.pids)
    )
    monkeypatch.setattr(rt, "request_window_close", dcs.window_close)
    memory = ExportMemory()
    memory.apply(b"\x00\x00\x06\x00F-15C\0")
    monkeypatch.setattr(rt, "read_dcsbios", lambda seconds, transport: (memory, 7))
    return dcs


def install(tmp_path: Path) -> rt.DcsInstall:
    exe = tmp_path / "DCS.exe"
    return rt.DcsInstall(path=str(tmp_path), executable=str(exe), version=None, modules=())


def mission(tmp_path: Path) -> Path:
    miz = tmp_path / "free.miz"
    miz.write_bytes(b"PK")
    return miz


def events(result: list[rt.SessionEvent]) -> list[str]:
    return [e.event for e in result]


def test_session_unpauses_reads_telemetry_and_quits(fake: FakeDcs, tmp_path: Path) -> None:
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits()
    )
    assert events(result) == [
        "launched",
        "loading",
        "briefing",
        "flying",
        "dcs-bios tcp",
        "dcs-bios udp",
        "bridge status",
        "quit requested",
        "exited",
    ]
    assert "acft='F-15C'" in result[4].detail
    assert json.loads(result[6].detail)["paused"] == "false"
    assert fake.closed == []  # the graceful bridge quit was enough


def test_session_cleans_up_a_hung_dcs_without_killing_it(fake: FakeDcs, tmp_path: Path) -> None:
    fake.log_lines = MIZ_LINES[:2]  # mission never loads
    fake.honours_quit = False
    limits = rt.SessionLimits(mission_timeout=30, exit_timeout=10)
    result = rt.run_session(install(tmp_path), tmp_path, mission(tmp_path), None, limits)
    assert events(result) == ["launched", "timeout", "quit requested", "WM_CLOSE sent", "exited"]
    assert fake.closed == [4242]


def test_session_refuses_when_dcs_already_runs(fake: FakeDcs, tmp_path: Path) -> None:
    fake.pids = [999]
    with pytest.raises(InvalidInputError):
        rt.run_session(install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits())
    assert fake.pids == [999]  # nothing launched, nothing closed
    assert fake.closed == []


def test_session_can_leave_briefing_paused(fake: FakeDcs, tmp_path: Path) -> None:
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits(unpause=False)
    )
    assert "left paused" in events(result)
    assert "flying" not in events(result)
    assert events(result)[-1] == "exited"


def test_missing_hook_status_still_closes_owned_window(
    fake: FakeDcs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rt, "bridge_status", lambda _: {})
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits(unpause=False)
    )
    assert "quit unavailable" in events(result)
    assert fake.closed == [4242]


@pytest.mark.parametrize("value", [-1.0, float("inf"), float("nan"), 601.0])
def test_session_rejects_unbounded_hold(value: float) -> None:
    with pytest.raises(ValueError, match="hold"):
        rt.SessionLimits(hold=value)


def test_describe_install_reads_version_and_modules(tmp_path: Path) -> None:
    (tmp_path / "bin-mt").mkdir()
    (tmp_path / "bin-mt" / "DCS.exe").write_bytes(b"")
    cfg = {"version": "2.9.30.28738", "modules": ["WORLD", "F-15C"]}
    (tmp_path / "autoupdate.cfg").write_text(json.dumps(cfg), encoding="utf-8")
    found = rt.describe_install(tmp_path)
    assert found.executable == str(tmp_path / "bin-mt" / "DCS.exe")
    assert (found.version, found.modules) == ("2.9.30.28738", ("WORLD", "F-15C"))


def test_game_screenshot_copies_only_the_new_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shots = tmp_path / "ScreenShots"
    shots.mkdir()
    (shots / "old.jpg").write_bytes(b"old")
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.sleep", lambda s: None)

    def fake_request(dcs_dir: Path, line: str) -> None:
        assert line == "shot 1-briefing"
        (shots / "Screen_261113_062600.jpg").write_bytes(b"new")

    monkeypatch.setattr(rt, "send_request", fake_request)
    copied = rt.game_screenshot(tmp_path, "1-briefing", tmp_path / "out")
    assert copied == tmp_path / "out" / "1-briefing.jpg"
    assert copied.read_bytes() == b"new"


def test_session_refuses_missing_hook(fake: FakeDcs, tmp_path: Path) -> None:
    (tmp_path / "Scripts/Hooks" / rt.HOOK_NAME).unlink()
    with pytest.raises(NotFoundError, match="not installed"):
        rt.run_session(install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits())
    assert fake.pids == []


def test_session_launch_oserror_is_structured(
    fake: FakeDcs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: object) -> int:
        raise OSError("cannot launch")

    monkeypatch.setattr(rt, "launch", fail)
    with pytest.raises(IoError, match="cannot launch"):
        rt.run_session(install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits())


def test_session_loading_without_player_times_out(fake: FakeDcs, tmp_path: Path) -> None:
    fake.log_lines = MIZ_LINES[:3]
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits(mission_timeout=1)
    )
    assert "loading" in events(result)
    assert "timeout" in events(result)
    assert events(result)[-1] == "exited"


def test_session_invalid_model_clock_stays_paused(
    fake: FakeDcs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rt, "bridge_status", lambda _: {"model_time": "bad"})
    monkeypatch.setattr(rt, "send_request", lambda *_: None)
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits(exit_timeout=1)
    )
    assert "still paused" in events(result)
    assert "flying" not in events(result)


def test_session_reports_capture_and_bios_failures_but_cleans_up(
    fake: FakeDcs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def capture(*_args: object) -> Path:
        raise IoError("capture unavailable")

    def read(*_args: object) -> tuple[ExportMemory, int]:
        raise OSError("BIOS disconnected")

    monkeypatch.setattr(rt, "game_screenshot", capture)
    monkeypatch.setattr(rt, "read_dcsbios", read)
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), tmp_path / "shots", rt.SessionLimits()
    )
    assert "screenshot failed" in events(result)
    assert "dcs-bios tcp failed" in events(result)
    assert "dcs-bios udp failed" in events(result)
    assert events(result)[-1] == "exited"


def test_session_does_not_close_an_already_exited_process(
    fake: FakeDcs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def exited(*_args: object) -> tuple[ExportMemory, int]:
        fake.exit()
        return ExportMemory(), 0

    monkeypatch.setattr(rt, "read_dcsbios", exited)
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits()
    )
    assert "quit requested" not in events(result)
    assert fake.closed == []


def test_session_reports_process_that_ignores_close(
    fake: FakeDcs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake.honours_quit = False
    monkeypatch.setattr(rt, "request_window_close", lambda _: None)
    result = rt.run_session(
        install(tmp_path), tmp_path, mission(tmp_path), None, rt.SessionLimits(exit_timeout=1)
    )
    assert events(result)[-1] == "still running"
    assert fake.pids == [4242]
