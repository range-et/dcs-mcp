# SPDX-License-Identifier: GPL-3.0-or-later
"""Allowlist, no-side-effect rejection and confirmation tests with fake transports."""

import time
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import actions, bios
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def action_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[bytes]]:
    path = tmp_path / "dcsctl"
    path.mkdir()
    (path / "status.txt").write_text("test")
    sent: list[bytes] = []
    monkeypatch.setattr(actions, "live_session", lambda *args: "session-one")

    def catalog(folder: Path, aircraft: str) -> BiosCatalog:
        identifier, maximum = actions.LIGHTS[aircraft]
        return BiosCatalog(
            aircraft=aircraft,
            modules=("Test",),
            definition_hashes={},
            controls=(
                BiosControl(
                    identifier=identifier,
                    module="Test",
                    category="Light",
                    description="Synthetic",
                    inputs=(BiosInput(interface="set_state", max_value=maximum),),
                    outputs=(BiosOutput(type="integer", address=2),),
                ),
            ),
        )

    monkeypatch.setattr(bios, "load_catalog", catalog)

    class FakeSocket:
        def __enter__(self) -> "FakeSocket":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def sendto(self, data: bytes, address: tuple[str, int]) -> None:
            assert address == ("127.0.0.1", 7778)
            sent.append(data)

    monkeypatch.setattr("dcsctl.adapters.actions.socket.socket", lambda *args: FakeSocket())
    monkeypatch.setattr(actions, "send_request", lambda path, line: sent.append(line.encode()))
    return tmp_path, sent


@pytest.mark.parametrize("aircraft", ["F-15C", "P-51D", "F-14B"])
def test_light_is_sent_once_and_confirmed(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch, aircraft: str
) -> None:
    path, sent = action_env
    identifier, maximum = actions.LIGHTS[aircraft]
    values = iter([0, maximum])

    def snapshot(*args: Any, **kwargs: Any) -> dict[str, Any]:
        if sent:
            assert kwargs["expected_values"] == {identifier: maximum}
        return {
            "state": "observed",
            "fields": {identifier: {"state": "fresh", "value": next(values)}},
        }

    monkeypatch.setattr(bios, "snapshot", snapshot)
    result = actions.set_light(path, aircraft, maximum, True)
    assert result["confirmed"] is True
    assert len(sent) == 1


@pytest.mark.parametrize(
    ("aircraft", "value", "allow"),
    [
        ("F-15C", 1, False),
        ("OTHER", 1, True),
        ("F-15C", 2, True),
        ("F-15C", -1, True),
        ("F-15C", True, True),
    ],
)
def test_rejected_action_sends_nothing(
    action_env: tuple[Path, list[bytes]], aircraft: str, value: int, allow: bool
) -> None:
    path, sent = action_env
    with pytest.raises(InvalidInputError):
        actions.set_light(path, aircraft, value, allow)
    assert sent == []


def test_stale_observation_prevents_toggle(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    monkeypatch.setattr(
        bios,
        "snapshot",
        lambda *args, **kwargs: {
            "fields": {"EXT_POSITION_LIGHT_LEFT": {"state": "stale", "value": 0}}
        },
    )
    with pytest.raises(InvalidInputError, match="fresh"):
        actions.set_light(path, "F-15C", 1, True)
    assert sent == []


def test_unconfirmed_toggle_is_not_retried(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    monkeypatch.setattr(
        bios,
        "snapshot",
        lambda *args, **kwargs: {
            "fields": {"EXT_POSITION_LIGHT_LEFT": {"state": "fresh", "value": 0}}
        },
    )
    result = actions.set_light(path, "F-15C", 1, True)
    assert result["confirmed"] is False
    assert sent == [b"navlights"]


def test_session_switch_before_send_refuses(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    states = iter(["one", "two"])
    monkeypatch.setattr(actions, "live_session", lambda *args: next(states))
    monkeypatch.setattr(
        bios,
        "snapshot",
        lambda *args, **kwargs: {
            "fields": {"EXT_POSITION_LIGHT_LEFT": {"state": "fresh", "value": 0}}
        },
    )
    with pytest.raises(InvalidInputError, match="Session changed"):
        actions.set_light(path, "F-15C", 1, True)
    assert sent == []


def test_live_session_rejects_missing_multiplayer_and_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {
        "protocol": "1",
        "multiplayer": "false",
        "paused": "false",
        "aircraft": "F-15C",
        "session": "one",
    }
    monkeypatch.setattr(actions, "bridge_status", lambda path: state)
    (tmp_path / "dcsctl").mkdir()
    (tmp_path / "dcsctl" / "status.txt").write_text("")
    assert actions.live_session(tmp_path, "F-15C") == "one"
    state["multiplayer"] = "true"
    with pytest.raises(InvalidInputError):
        actions.live_session(tmp_path, "F-15C")
    state["multiplayer"] = "false"
    now = time.time()
    monkeypatch.setattr("dcsctl.adapters.actions.time.time", lambda: now + 10)
    with pytest.raises(InvalidInputError, match="stale"):
        actions.live_session(tmp_path, "F-15C")
