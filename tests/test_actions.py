# SPDX-License-Identifier: GPL-3.0-or-later
"""Allowlist, no-side-effect rejection and confirmation tests with fake transports."""

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from dcsctl.adapters import actions, bios
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError, IoError


def test_action_lock_covers_observation_and_releases_on_error(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, sent = action_env
    calls = 0

    def overlapping(*args: object) -> str:
        nonlocal calls
        calls += 1
        with pytest.raises(IoError, match="Another cockpit action"):
            actions.set_light(root, "F-15C", 1, True)
        raise InvalidInputError("outer observation failed")

    monkeypatch.setattr(actions, "live_session", overlapping)
    with pytest.raises(InvalidInputError, match="outer observation failed"):
        actions.set_light(root, "F-15C", 1, True)
    assert calls == 1
    assert sent == []
    with actions._action_lock(root):
        pass  # Exception released the lock.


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
                    outputs=(BiosOutput(type="integer", address=64),),
                ),
                BiosControl(
                    identifier="_ACFT_NAME",
                    module="Test",
                    category="Metadata",
                    description="",
                    inputs=(),
                    outputs=(BiosOutput(type="string", address=0, max_length=24),),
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


def stream(
    monkeypatch: pytest.MonkeyPatch,
    aircraft: str,
    values: list[int | None],
    age: float = 0,
) -> list[int]:
    calls: list[int] = []
    clock = [100.0]
    monkeypatch.setattr("dcsctl.adapters.actions.time.monotonic", lambda: clock[0])

    def read(
        seconds: float, transport: str, stop: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        assert seconds == 60
        assert transport == "tcp"
        calls.append(1)
        memory = ExportMemory()
        count = 0
        for value in values:
            clock[0] += 1
            name = aircraft.encode().ljust(24, b"\0")
            packet = b"\0\0\x18\0" + name
            if value is not None:
                packet += b"\x40\0\x02\0" + value.to_bytes(2, "little")
            memory.apply(packet, received_at=clock[0] - age)
            count += 1
            if stop(memory):
                break
        return memory, count

    monkeypatch.setattr(actions, "read_dcsbios", read)
    return calls


@pytest.mark.parametrize("aircraft", ["F-15C", "P-51D", "F-14B"])
def test_light_is_sent_once_and_confirmed(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch, aircraft: str
) -> None:
    path, sent = action_env
    _, maximum = actions.LIGHTS[aircraft]
    calls = stream(monkeypatch, aircraft, [0, maximum])
    result = actions.set_light(path, aircraft, maximum, True)
    assert result["confirmed"] is True
    assert len(sent) == 1
    assert calls == [1]  # subscription stays open across command and confirmation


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
    stream(monkeypatch, "F-15C", [0], age=2)
    with pytest.raises(InvalidInputError, match="fresh"):
        actions.set_light(path, "F-15C", 1, True)
    assert sent == []


def test_unconfirmed_toggle_is_not_retried(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    stream(monkeypatch, "F-15C", [0, 0])
    result = actions.set_light(path, "F-15C", 1, True)
    assert result["confirmed"] is False
    assert sent == [b"navlights"]


def test_session_switch_before_send_refuses(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    states = iter(["one", "two"])
    monkeypatch.setattr(actions, "live_session", lambda *args: next(states))
    stream(monkeypatch, "F-15C", [0])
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


def test_already_set_is_confirmed_without_a_second_subscription(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    calls = stream(monkeypatch, "F-14B", [8])
    result = actions.set_light(path, "F-14B", 8, True)
    assert result["confirmed"] is True
    assert result["sent"] is False
    assert calls == [1]
    assert sent == []


@pytest.mark.parametrize("missing", ["control", "input", "output"])
def test_lighting_definition_gaps_never_send(
    action_env: tuple[Path, list[bytes]],
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    root, sent = action_env
    catalog = bios.load_catalog(Path(), "F-14B")
    if missing == "control":
        updated = catalog.model_copy(update={"controls": ()})
    else:
        control = catalog.controls[0].model_copy(
            update={"inputs" if missing == "input" else "outputs": ()}
        )
        updated = catalog.model_copy(update={"controls": (control, *catalog.controls[1:])})
    monkeypatch.setattr(bios, "load_catalog", lambda *_args: updated)
    with pytest.raises(InvalidInputError, match=r"Installed DCS-BIOS lacks|does not match"):
        actions.set_light(root, "F-14B", 8, True)
    assert sent == []


def test_f14_waits_through_dimmer_animation(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    stream(monkeypatch, "F-14B", [8, 5, 2, 0])
    result = actions.set_light(path, "F-14B", 0, True)
    assert result["confirmed"] is True
    assert result["frames"] == 4
    assert sent == [b"PLT_LIGHT_INTENT_CONSOLE 0\n"]


def test_wrong_aircraft_stream_cannot_send(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    stream(monkeypatch, "OTHER", [0, 1])
    with pytest.raises(InvalidInputError, match="fresh"):
        actions.set_light(path, "F-15C", 1, True)
    assert sent == []


def test_no_observation_cannot_send(
    action_env: tuple[Path, list[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, sent = action_env
    stream(monkeypatch, "F-15C", [None])
    with pytest.raises(InvalidInputError, match="fresh"):
        actions.set_light(path, "F-15C", 1, True)
    assert sent == []
