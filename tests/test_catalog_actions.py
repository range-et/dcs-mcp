# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic installed command interfaces and no-live-side-effect transport tests."""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import bios, catalog_actions
from dcsctl.core.bios_catalog import BiosInput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[str]]:
    folder = bios.definitions(tmp_path)
    folder.mkdir(parents=True)
    controls: dict[str, dict[str, Any]] = {
        "LEVEL": {
            "control_type": "selector",
            "inputs": [{"interface": "set_state", "max_value": 7}],
            "outputs": [{"type": "integer", "address": 20, "mask": 7, "max_value": 7}],
        },
        "DIAL": {
            "inputs": [
                {"interface": "variable_step", "max_value": 100},
                {"interface": "fixed_step"},
            ]
        },
        "SWITCH": {"inputs": [{"interface": "action", "argument": "TOGGLE"}]},
        "RADIO": {"inputs": [{"interface": "set_string"}]},
        "RIO_CAP_BTN_1": {
            "control_type": "selector",
            "inputs": [{"interface": "set_state", "max_value": 1}],
        },
        "PUSH": {
            "control_type": "push_button",
            "inputs": [{"interface": "set_state", "max_value": 1}],
        },
        "UNKNOWN": {"inputs": [{"interface": "something_new"}]},
    }
    for identifier, raw in controls.items():
        raw["identifier"] = identifier
    docs: dict[str, Any] = {
        "AircraftAliases": {a: ["Test"] for a in catalog_actions.AIRCRAFT},
        "Test": {"Panel": controls},
        "MetadataStart": {
            "Metadata": {
                "_ACFT_NAME": {
                    "identifier": "_ACFT_NAME",
                    "outputs": [{"type": "string", "address": 0, "max_length": 8}],
                }
            }
        },
        "MetadataEnd": {},
    }
    for name, document in docs.items():
        (folder / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")
    sent: list[str] = []
    monkeypatch.setattr(
        catalog_actions, "_send", lambda identifier, wire: sent.append(f"{identifier} {wire}")
    )
    monkeypatch.setattr(catalog_actions, "live_session", lambda *_args: "one")
    monkeypatch.setattr(
        catalog_actions,
        "bridge_status",
        lambda *_args: {"session": "one", "aircraft": "F-14B", "paused": "false"},
    )
    return tmp_path, sent


def test_catalogue_retains_all_interfaces_and_uncertain_seat(
    environment: tuple[Path, list[str]],
) -> None:
    root, sent = environment
    result = catalog_actions.catalogue(root, "F-14BU")
    assert result["count"] == 7
    controls = result["controls"]
    assert isinstance(controls, list)
    by_id = {item["identifier"]: item for item in controls if isinstance(item, dict)}
    assert by_id["LEVEL"]["control_type"] == "selector"
    assert "unverified" in str(by_id["RIO_CAP_BTN_1"]["seat"])
    assert "conservative" in str(by_id["RIO_CAP_BTN_1"]["momentary_policy"])
    assert sent == []


@pytest.mark.parametrize(
    ("identifier", "interface", "argument", "wire"),
    [
        ("DIAL", "variable_step", -100, "-100"),
        ("DIAL", "variable_step", 100, "+100"),
        ("DIAL", "variable_step", "+100", "+100"),
        ("DIAL", "fixed_step", "INC", "INC"),
        ("DIAL", "fixed_step", "DEC", "DEC"),
        ("SWITCH", "action", "TOGGLE", "TOGGLE"),
        ("RADIO", "set_string", "123.45", "123.45"),
    ],
)
def test_advertised_interfaces_send_once_without_effect_claim(
    environment: tuple[Path, list[str]],
    identifier: str,
    interface: str,
    argument: str | int,
    wire: str,
) -> None:
    root, sent = environment
    result = catalog_actions.execute(root, "P-51D", identifier, interface, argument, True)
    assert sent == [f"{identifier} {wire}"]
    assert result["sent"] is True
    assert result["confirmed"] is False


@pytest.mark.parametrize(
    ("identifier", "interface", "argument"),
    [
        ("LEVEL", "set_state", 8),
        ("LEVEL", "set_state", True),
        ("LEVEL", "set_state", "1\nSWITCH TOGGLE"),
        ("DIAL", "variable_step", -101),
        ("DIAL", "fixed_step", "TOGGLE"),
        ("SWITCH", "action", "INC"),
        ("RADIO", "set_string", "line\nline"),
        ("RADIO", "set_string", "é"),
        ("RADIO", "set_string", "x" * 129),
        ("RIO_CAP_BTN_1", "set_state", 1),
        ("DIAL", "press", 1),
        ("UNKNOWN", "something_new", "X"),
    ],
)
def test_invalid_inputs_do_not_send(
    environment: tuple[Path, list[str]],
    identifier: str,
    interface: str,
    argument: str | int,
) -> None:
    root, sent = environment
    with pytest.raises(InvalidInputError):
        catalog_actions.execute(root, "F-14B", identifier, interface, argument, True)
    assert sent == []


def test_opt_in_aircraft_session_and_cancellation_guards(
    environment: tuple[Path, list[str]],
) -> None:
    root, sent = environment
    with pytest.raises(InvalidInputError, match="explicit"):
        catalog_actions.execute(root, "P-51D", "SWITCH", "action", "TOGGLE", False)
    with pytest.raises(InvalidInputError, match="allowlist"):
        catalog_actions.execute(root, "Other", "SWITCH", "action", "TOGGLE", True)
    with pytest.raises(InvalidInputError, match="session"):
        catalog_actions.execute(
            root, "P-51D", "SWITCH", "action", "TOGGLE", True, expected_session="old"
        )
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        catalog_actions.execute(root, "P-51D", "SWITCH", "action", "TOGGLE", True, stop)
    assert sent == []


@pytest.mark.parametrize(
    ("identifier", "interface"), [("RIO_CAP_BTN_1", "press"), ("PUSH", "set_state")]
)
def test_press_releases_even_if_cancelled_after_press(
    environment: tuple[Path, list[str]],
    monkeypatch: pytest.MonkeyPatch,
    identifier: str,
    interface: str,
) -> None:
    root, sent = environment
    stop = threading.Event()

    def send(name: str, wire: str) -> None:
        sent.append(f"{name} {wire}")
        stop.set()

    monkeypatch.setattr(catalog_actions, "_send", send)
    result = catalog_actions.execute(root, "F-14B", identifier, interface, 1, True, stop)
    assert sent == [f"{identifier} 1", f"{identifier} 0"]
    assert result["release_sent"] is True
    assert result["confirmed"] is False


def test_press_release_attempted_if_initial_transport_raises(
    environment: tuple[Path, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, sent = environment

    def send(identifier: str, wire: str) -> None:
        sent.append(f"{identifier} {wire}")
        if wire == "1":
            raise OSError("synthetic send failure")

    monkeypatch.setattr(catalog_actions, "_send", send)
    with pytest.raises(OSError, match="synthetic"):
        catalog_actions.execute(root, "F-14B", "PUSH", "press", 1, True)
    assert sent == ["PUSH 1", "PUSH 0"]


def test_release_never_reaches_replacement_aircraft(
    environment: tuple[Path, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, sent = environment
    monkeypatch.setattr(
        catalog_actions, "bridge_status", lambda *_args: {"session": "new", "aircraft": "P-51D"}
    )
    result = catalog_actions.execute(root, "F-14B", "PUSH", "press", 1, True)
    assert sent == ["PUSH 1"]
    assert result["release_sent"] is False
    assert "unavailable" in str(result["release_status"])
    assert result["confirmed"] is False


@pytest.mark.parametrize(
    "outcome", ["verified", "noop", "stale", "wrong_aircraft", "unchanged", "session_changed"]
)
def test_only_fresh_matched_control_positions_verify(
    environment: tuple[Path, list[str]],
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    root, sent = environment
    clock = [10.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])

    def read(
        _seconds: float, _transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        memory = ExportMemory()
        name = b"Wrong\0\0\0" if outcome == "wrong_aircraft" else b"F-14B\0\0\0"
        initial = 3 if outcome == "noop" else 0
        age = 2 if outcome == "stale" else 0
        memory.apply(
            b"\0\0\x08\0" + name + b"\x14\0\x02\0" + bytes([initial, 0]), received_at=10 - age
        )
        if not observe(memory):
            clock[0] += 0.1
            if outcome != "unchanged":
                memory.apply(b"\x14\0\x02\0\x03\0", received_at=clock[0])
            observe(memory)
        if outcome == "session_changed":
            monkeypatch.setattr(catalog_actions, "live_session", lambda *_args: "two")
        return memory, 2

    monkeypatch.setattr(catalog_actions, "read_dcsbios", read)
    if outcome in ("stale", "wrong_aircraft"):
        with pytest.raises(InvalidInputError, match="fresh"):
            catalog_actions.execute(root, "F-14B", "LEVEL", "set_state", 3, True)
        assert sent == []
    else:
        result = catalog_actions.execute(root, "F-14B", "LEVEL", "set_state", 3, True)
        assert result["confirmed"] is (outcome in ("verified", "noop"))
        assert sent == ([] if outcome == "noop" else ["LEVEL 3"])


def test_mismatched_or_undeclared_output_range_never_verifies(
    environment: tuple[Path, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, sent = environment
    path = bios.definitions(root) / "Test.json"
    document = json.loads(path.read_text())
    document["Panel"]["LEVEL"]["outputs"][0]["max_value"] = 65535
    path.write_text(json.dumps(document))
    monkeypatch.setattr(
        catalog_actions, "read_dcsbios", lambda *_args: pytest.fail("must not compare ranges")
    )
    result = catalog_actions.execute(root, "TF-51D", "LEVEL", "set_state", 3, True)
    assert result["sent"] is True
    assert result["confirmed"] is False
    assert sent == ["LEVEL 3"]


def test_catalogue_cover_pilot_and_output_only_controls(
    environment: tuple[Path, list[str]],
) -> None:
    root, _ = environment
    path = bios.definitions(root) / "Test.json"
    document = json.loads(path.read_text())
    document["Panel"]["PLT_COVER"] = {
        "identifier": "PLT_COVER",
        "description": "Button cover",
        "inputs": [{"interface": "set_state", "max_value": 1}],
    }
    document["Panel"]["OUTPUT_ONLY"] = {"identifier": "OUTPUT_ONLY", "outputs": []}
    path.write_text(json.dumps(document))
    report = catalog_actions.catalogue(root, "F-14B")
    assert "pilot control" in str(report)
    assert "OUTPUT_ONLY" not in str(report)


@pytest.mark.parametrize(
    ("spec", "value"),
    [
        (BiosInput(interface="set_state", max_value=1), 0.5),
        (BiosInput(interface="set_state"), 1),
        (BiosInput(interface="set_string"), 1),
    ],
)
def test_interface_arguments_require_declared_type_and_bounds(spec: BiosInput, value: Any) -> None:
    with pytest.raises(InvalidInputError):
        catalog_actions._argument(spec, value)


def test_local_udp_wire_is_single_line_and_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    socket = MagicMock()
    monkeypatch.setattr("dcsctl.adapters.catalog_actions.socket.socket", socket)
    catalog_actions._send("PUSH", "1")
    socket.return_value.__enter__.return_value.sendto.assert_called_once_with(
        b"PUSH 1\n", ("127.0.0.1", 7778)
    )


def test_unknown_control_and_duration_never_send(environment: tuple[Path, list[str]]) -> None:
    root, sent = environment
    for seconds in (0, 11, float("nan")):
        with pytest.raises(InvalidInputError, match="duration"):
            catalog_actions.execute(root, "F-14B", "PUSH", "press", 1, True, seconds=seconds)
    with pytest.raises(InvalidInputError, match="advertised"):
        catalog_actions.execute(root, "F-14B", "UNKNOWN_ID", "press", 1, True)
    assert not sent


def test_verification_requires_identity_and_honors_read_cancellation(
    environment: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, sent = environment
    stop = threading.Event()

    def cancelled_read(
        _seconds: float, _transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        stop.set()
        memory = ExportMemory()
        assert observe(memory) is True
        return memory, 0

    monkeypatch.setattr(catalog_actions, "read_dcsbios", cancelled_read)
    with pytest.raises(InvalidInputError, match="fresh"):
        catalog_actions.execute(root, "F-14B", "LEVEL", "set_state", 3, True, stop)
    stop.clear()
    (bios.definitions(root) / "MetadataStart.json").write_text("{}")
    with pytest.raises(InvalidInputError, match="identity"):
        catalog_actions.execute(root, "F-14B", "LEVEL", "set_state", 3, True, stop)
    assert not sent


def test_release_transport_failure_keeps_outcome_uncertain(
    environment: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, sent = environment

    def send(identifier: str, wire: str) -> None:
        sent.append(f"{identifier} {wire}")
        if wire == "0":
            raise OSError("release failed")

    monkeypatch.setattr(catalog_actions, "_send", send)
    result = catalog_actions.execute(root, "F-14B", "PUSH", "press", 1, True)
    assert result["sent"] is True
    assert result["confirmed"] is False
    assert result["release_sent"] is False
    assert "release failed" in str(result["verification"])
