# SPDX-License-Identifier: GPL-3.0-or-later
"""Gear actions must be authorized, session-bound, one-shot and observed."""

import os
import threading
from pathlib import Path

import pytest

from dcsctl.adapters import actions
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def gear_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, dict[str, str], list[str]]:
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    path = folder / "status.txt"
    path.write_text("fixture")
    state = {
        "protocol": "1",
        "session": "one",
        "aircraft": "F-15C",
        "paused": "false",
        "multiplayer": "false",
        "gear_capability": "F-15C-v1",
        "gear_position": "1",
        "gear_ias_mps": "100",
        "gear_agl_m": "1000",
        "request_seq": "0",
        "last": "",
    }
    sent: list[str] = []
    monkeypatch.setattr(actions, "bridge_status", lambda _root: dict(state))

    def send(_root: Path, command: str, *, expected_session: str) -> int:
        assert expected_session == "one"
        sent.append(command)
        state.update(request_seq="1", last=f"{command} accepted", gear_position="0")
        stamp = path.stat().st_mtime_ns + 1000
        os.utime(path, ns=(stamp, stamp))
        return 1

    monkeypatch.setattr(actions, "send_request", send)
    return tmp_path, state, sent


def test_gear_confirmed_and_noop(gear_env: tuple[Path, dict[str, str], list[str]]) -> None:
    root, state, sent = gear_env
    result = actions.set_gear(root, "up", True)
    assert result["confirmed"] is True
    assert result["sent"] is True
    assert sent == ["gear up"]
    result = actions.set_gear(root, "up", True)
    assert result["confirmed"] is True
    assert result["sent"] is False
    assert sent == ["gear up"]
    state["gear_position"] = "0.995"
    assert actions.set_gear(root, "down", True)["sent"] is False


def test_gear_invalid_timeout_and_cancel_during_preflight(
    gear_env: tuple[Path, dict[str, str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _, sent = gear_env
    with pytest.raises(InvalidInputError, match="timeout"):
        actions.set_gear(root, "up", True, timeout=float("nan"))
    stop = threading.Event()
    monkeypatch.setattr(actions, "_gear_envelope", lambda *_args: stop.set())
    with pytest.raises(InterruptedError, match="before sending"):
        actions.set_gear(root, "up", True, stop)
    assert sent == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("aircraft", "F-14B"),
        ("paused", "true"),
        ("multiplayer", "true"),
        ("gear_capability", ""),
        ("gear_position", "nan"),
        ("gear_position", "bad"),
        ("gear_agl_m", "4.9"),
        ("gear_ias_mps", "nan"),
        ("gear_ias_mps", ""),
    ],
)
def test_gear_refuses_before_sending(
    gear_env: tuple[Path, dict[str, str], list[str]], field: str, value: str
) -> None:
    root, state, sent = gear_env
    state[field] = value
    with pytest.raises(InvalidInputError):
        actions.set_gear(root, "up", True)
    assert sent == []


def test_gear_opt_in_cancel_speed_and_stale_guards(
    gear_env: tuple[Path, dict[str, str], list[str]],
) -> None:
    root, state, sent = gear_env
    with pytest.raises(InvalidInputError, match="opt-in"):
        actions.set_gear(root, "up", False)
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError, match="before sending"):
        actions.set_gear(root, "up", True, stop)
    state.update(gear_position="0", gear_ias_mps="129")
    with pytest.raises(InvalidInputError, match="airspeed"):
        actions.set_gear(root, "down", True)
    os.utime(root / "dcsctl/status.txt", (1, 1))
    with pytest.raises(InvalidInputError, match="stale"):
        actions.set_gear(root, "up", True)
    assert sent == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("session", "two"),
        ("request_seq", "2"),
        ("last", "gear refused"),
        ("gear_position", "0.5"),
        ("gear_capability", ""),
    ],
)
def test_gear_never_claims_uncorrelated_or_unobserved_success(
    gear_env: tuple[Path, dict[str, str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: str,
) -> None:
    root, state, sent = gear_env
    original = vars(actions)["send_request"]

    def send(path: Path, command: str, *, expected_session: str | None = None) -> int:
        seq = original(path, command, expected_session=expected_session)
        assert isinstance(seq, int)
        state[field] = value
        return seq

    monkeypatch.setattr(actions, "send_request", send)
    result = actions.set_gear(root, "up", True, timeout=0.21)
    assert result["confirmed"] is False
    assert result["sent"] is True
    assert sent == ["gear up"]


@pytest.mark.parametrize("cancel", [False, True])
def test_gear_requires_new_observation_and_reports_cancelled_send(
    gear_env: tuple[Path, dict[str, str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
    cancel: bool,
) -> None:
    root, state, sent = gear_env
    stop = threading.Event()

    def send(_root: Path, command: str, *, expected_session: str | None = None) -> int:
        sent.append(command)
        state.update(gear_position="0", request_seq="1", last="gear up accepted")
        if cancel:
            stop.set()
        return 1

    monkeypatch.setattr(actions, "send_request", send)
    result = actions.set_gear(root, "up", True, stop, timeout=0.21)
    assert result["confirmed"] is False
    assert result["sent"] is True
    assert sent == ["gear up"]


def test_gear_executor_rechecks_original_session(
    gear_env: tuple[Path, dict[str, str], list[str]],
) -> None:
    root, _state, sent = gear_env
    with pytest.raises(InvalidInputError, match="during recognition"):
        actions.set_gear(root, "up", True, expected_session="old-session")
    assert sent == []
