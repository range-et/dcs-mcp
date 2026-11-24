# SPDX-License-Identifier: GPL-3.0-or-later
"""WinMM adapter boundary tests; no physical input needed."""

from typing import Any

import pytest

from dcsctl.adapters import controllers as joy
from dcsctl.core.errors import InvalidInputError, IoError


class FakeWinMM:
    connected = True

    def joyGetNumDevs(self) -> int:  # noqa: N802 - WinMM symbol
        return 2

    def joyGetDevCapsW(self, slot: int, pointer: Any, size: int) -> int:  # noqa: N802
        if slot == 1:
            return 1
        caps = pointer._obj
        caps.name = "Synthetic stick"
        caps.mid = 1
        caps.pid = 2
        caps.caps = 31
        caps.buttons = 26
        for name in joy.AXES:
            setattr(caps, name + "max", 65535)
        return 0

    def joyGetPosEx(self, slot: int, pointer: Any) -> int:  # noqa: N802
        pointer._obj.x = 32768
        return 0 if self.connected else 1


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeWinMM:
    fake = FakeWinMM()
    monkeypatch.setattr(joy, "_api", lambda: fake)
    monkeypatch.setattr(joy, "_name", lambda caps: str(caps.name))
    return fake


def test_enumeration_and_disconnected_device(api: FakeWinMM) -> None:
    (device,) = joy.enumerate_controllers()
    assert device.name == "Synthetic stick"
    assert device.axes == joy.AXES
    assert device.buttons == 26
    assert device.has_pov
    assert joy.positions(0)["x"] == 32768
    api.connected = False
    assert not joy.enumerate_controllers()[0].connected
    with pytest.raises(IoError):
        joy.positions(0)


def test_bounded_sampling(api: FakeWinMM, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    monkeypatch.setattr("dcsctl.adapters.controllers.time.monotonic", lambda: now)
    monkeypatch.setattr("dcsctl.adapters.controllers.time.sleep", sleep)
    recording = joy.sample("winmm:0001:0002:0", "x", 0.025, "rest")
    assert recording.sweep == (32768,) * 3
    assert recording.rest == recording.sweep
    assert now == 0.025


@pytest.mark.parametrize("seconds", [0, -1, 61, float("nan")])
def test_invalid_capture_duration(api: FakeWinMM, seconds: float) -> None:
    with pytest.raises(InvalidInputError):
        joy.sample("x", "x", seconds, "sweep")


def test_unknown_device_axis_or_slot(api: FakeWinMM) -> None:
    with pytest.raises(InvalidInputError):
        joy.sample("unknown", "x", 1, "sweep")
    with pytest.raises(InvalidInputError):
        joy.positions(-1)


def test_sampling_scheduler_delay_reports_no_samples(
    api: FakeWinMM, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticks = iter([0.0, 10.0])
    monkeypatch.setattr("dcsctl.adapters.controllers.time.monotonic", lambda: next(ticks))
    with pytest.raises(IoError, match="No controller samples"):
        joy.sample("winmm:0001:0002:0", "x", 1, "sweep")
