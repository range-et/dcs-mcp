# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogue contracts and independent safety boundaries found in mutation review."""

import codecs
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from pydantic import JsonValue

from dcsctl.adapters import catalog_actions as actions
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError


def control(
    identifier: str = "LEVEL",
    *,
    kind: str = "selector",
    description: str = "Level selector",
    inputs: tuple[BiosInput, ...] = (BiosInput(interface="set_state", max_value=7),),
    outputs: tuple[BiosOutput, ...] = (),
) -> BiosControl:
    return BiosControl(
        identifier=identifier,
        module="Synthetic",
        category="Panel",
        description=description,
        control_type=kind,
        inputs=inputs,
        outputs=outputs,
    )


@pytest.mark.parametrize("kind", ["push_button", "momentary", "spring_loaded"])
def test_explicit_momentary_metadata_independently_requires_pulse(kind: str) -> None:
    item = control(kind=kind, inputs=(BiosInput(interface="set_state", max_value=1),))
    assert actions._momentary(item)
    assert actions._command(item, "set_state", 1)[:2] == ("1", True)


@pytest.mark.parametrize(
    ("identifier", "description", "expected"),
    [
        ("COVER", "Button cover", False),
        ("STARTER", "Engine", True),
        ("LEVEL", "Push to test", True),
        ("LEVEL_BUTTON", "Test", True),
    ],
)
def test_conservative_labels_and_cover_exception(
    identifier: str,
    description: str,
    expected: bool,
) -> None:
    assert actions._momentary(control(identifier, description=description)) is expected


@pytest.mark.parametrize("argument", [True, 0, "0", 2, "2"])
def test_press_needs_literal_one_not_boolean_or_other_state(argument: str | int) -> None:
    item = control(inputs=(BiosInput(interface="set_state", max_value=1),))
    with pytest.raises(InvalidInputError):
        actions._command(item, "press", argument)


@pytest.mark.parametrize("interface", ["set_state", "variable_step"])
def test_press_needs_binary_absolute_interface(interface: str) -> None:
    item = control(inputs=(BiosInput(interface=interface, max_value=7),))
    with pytest.raises(InvalidInputError):
        actions._command(item, "press", 1)


def test_press_text_one_and_explicit_release() -> None:
    item = control("RIO_TEST_BTN_A", inputs=(BiosInput(interface="set_state", max_value=1),))
    assert actions._command(item, "press", "1")[:2] == ("1", True)
    assert actions._command(item, "set_state", 0)[:2] == ("0", False)


def test_later_advertised_action_argument_is_considered() -> None:
    specs = (
        BiosInput(interface="action", argument="ON"),
        BiosInput(interface="action", argument="OFF"),
    )
    assert actions._command(control(inputs=specs), "action", "OFF") == ("OFF", False, specs[1])


def test_momentary_nonbinary_absolute_control_is_rejected() -> None:
    with pytest.raises(InvalidInputError):
        actions._command(control(kind="momentary"), "set_state", 1)


def test_shifted_output_range_and_pulse_never_verify_held_position() -> None:
    output = BiosOutput(type="integer", address=20, mask=28, shift_by=2, max_value=7)
    item = control(outputs=(output,))
    assert actions._output(item, item.inputs[0], False) == output
    assert actions._output(item, item.inputs[0], True) is None
    assert actions._output(item, BiosInput(interface="variable_step", max_value=7), False) is None


def test_transport_constructs_ipv4_udp_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = MagicMock()
    monkeypatch.setattr(socket, "socket", factory)
    actions._send("LEVEL", "3")
    factory.assert_called_once_with(socket.AF_INET, socket.SOCK_DGRAM)
    factory.return_value.__enter__.return_value.sendto.assert_called_once_with(
        b"LEVEL 3\n", ("127.0.0.1", 7778)
    )


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[tuple[str, str]]]:
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text(
        "protocol=1\nsession=one\naircraft=P-51D\npaused=false\nmultiplayer=false\n"
    )
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(actions, "_send", lambda identifier, wire: sent.append((identifier, wire)))
    return tmp_path, sent


def install(monkeypatch: pytest.MonkeyPatch, *items: BiosControl) -> BiosCatalog:
    name = control(
        "_ACFT_NAME", inputs=(), outputs=(BiosOutput(type="string", address=0, max_length=8),)
    )
    catalog = BiosCatalog(
        aircraft="P-51D",
        modules=("Synthetic",),
        controls=(*items, name),
        definition_hashes={"Synthetic.json": "synthetic-digest"},
    )
    monkeypatch.setattr(actions, "_load", lambda root, aircraft: catalog)
    return catalog


def test_catalogue_schema_preserves_definition_and_wrapper_capability(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    output = BiosOutput(type="integer", address=20, mask=7, max_value=7)
    level = control(outputs=(output,))
    button = control(
        "PLT_TEST", kind="momentary", inputs=(BiosInput(interface="set_state", max_value=1),)
    )
    relative = control("DIAL", inputs=(BiosInput(interface="variable_step", max_value=1),))
    catalog = install(monkeypatch, level, button, relative)
    result = actions.catalogue(tmp_path, "P-51D")
    assert set(result) == {
        "aircraft",
        "provider",
        "controls",
        "count",
        "definition_hashes",
        "capability",
        "jester",
        "verification",
    }
    assert result["aircraft"] == "P-51D"
    assert result["provider"] == "installed-dcs-bios"
    assert result["definition_hashes"] == catalog.definition_hashes
    rows = result["controls"]
    assert isinstance(rows, list)
    for row, item, wrappers in zip(
        rows, (level, button, relative), ([], ["press 1 (150ms then release0)"], []), strict=True
    ):
        assert isinstance(row, dict)
        assert set(row) == {
            "identifier",
            "description",
            "category",
            "module",
            "control_type",
            "seat",
            "inputs",
            "outputs",
            "wrappers",
            "momentary_policy",
        }
        for key in ("identifier", "description", "category", "module", "control_type"):
            assert row[key] == getattr(item, key)
        assert row["inputs"] == [i.model_dump(mode="json") for i in item.inputs]
        assert row["outputs"] == [o.model_dump(mode="json") for o in item.outputs]
        assert row["wrappers"] == wrappers
    assert isinstance(rows[0], dict)
    assert rows[0]["momentary_policy"] == "single command; no automatic retry"


def test_unverified_result_contract_and_real_profile_session(
    profile: tuple[Path, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, sent = profile
    install(
        monkeypatch, control("SWITCH", inputs=(BiosInput(interface="action", argument="TOGGLE"),))
    )
    result = actions.execute(root, "P-51D", "SWITCH", "action", "TOGGLE", True)
    assert result == {
        "aircraft": "P-51D",
        "identifier": "SWITCH",
        "interface": "action",
        "argument": "TOGGLE",
        "session": "one",
        "provider": "dcs-bios",
        "seat": "seat not declared by installed definition",
        "sent": True,
        "confirmed": False,
        "observed": None,
        "before": None,
        "release_sent": False,
        "release_status": "not required",
        "verification": "sent/unconfirmed; no aircraft effect inferred",
        "retry": "none",
    }
    assert sent == [("SWITCH", "TOGGLE")]


@pytest.mark.parametrize("seconds", [None, 0.5, 10.0])
@pytest.mark.parametrize("outcome", ["fresh", "same_time", "wrong_target", "changed", "error"])
def test_confirmation_needs_later_matching_sample_and_retains_evidence(
    profile: tuple[Path, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
    seconds: float | None,
    outcome: str,
) -> None:
    root, sent = profile
    output = BiosOutput(type="integer", address=20, mask=7, max_value=7)
    install(monkeypatch, control(outputs=(output,)))
    monkeypatch.setattr(time, "monotonic", lambda: 10.0)

    def read(
        duration: float, transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        assert duration == (3 if seconds is None else seconds)
        assert transport == "tcp"
        memory = ExportMemory()
        memory.apply(b"\0\0\x08\0P-51D\0\0\0\x14\0\x02\0\0\0", received_at=10.0)
        assert observe(memory) is False
        timestamp = 10.0 if outcome == "same_time" else 10.1
        value = 2 if outcome == "wrong_target" else 3
        memory.apply(b"\x14\0\x02\0" + bytes((value, 0)), received_at=timestamp)
        assert observe(memory) is (outcome not in ("same_time", "wrong_target"))
        if outcome == "changed":
            (root / "dcsctl/status.txt").write_text(
                "protocol=1\nsession=two\naircraft=P-51D\npaused=false\nmultiplayer=false\n"
            )
        if outcome == "error":
            raise OSError("stream failed after observation")
        return memory, 2

    monkeypatch.setattr(actions, "read_dcsbios", read)
    if seconds is None:
        result = actions.execute(root, "P-51D", "LEVEL", "set_state", 3, True)
    else:
        result = actions.execute(root, "P-51D", "LEVEL", "set_state", 3, True, seconds=seconds)
    assert sent == [("LEVEL", "3")]
    assert result["sent"] is True
    assert result["before"] == 0
    assert result["confirmed"] is (outcome == "fresh")
    assert result["observed"] == (3 if outcome == "fresh" else None)
    assert isinstance(result["verification"], str)
    if outcome == "fresh":
        assert "fresh control position" in result["verification"]
    elif outcome in ("changed", "error"):
        assert "unconfirmed" in result["verification"]


def test_pulse_is_bounded_and_release_uses_original_profile(
    profile: tuple[Path, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, sent = profile
    output = BiosOutput(type="integer", address=20, mask=1, max_value=1)
    install(
        monkeypatch,
        control(
            "PRESS",
            kind="momentary",
            inputs=(BiosInput(interface="set_state", max_value=1),),
            outputs=(output,),
        ),
    )
    stop = threading.Event()
    waits: list[float | None] = []

    def bounded_wait(timeout: float | None = None) -> bool:
        waits.append(timeout)
        assert timeout == 0.15
        return False

    monkeypatch.setattr(stop, "wait", bounded_wait)
    result = actions.execute(root, "P-51D", "PRESS", "press", 1, True, stop)
    assert waits == [0.15]
    assert sent == [("PRESS", "1"), ("PRESS", "0")]
    assert result["release_sent"] is True
    assert "physical release unverified" in str(result["release_status"])
    assert result["confirmed"] is False


def test_noop_explains_position_evidence_without_sending(
    profile: tuple[Path, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, sent = profile
    install(
        monkeypatch, control(outputs=(BiosOutput(type="integer", address=20, mask=7, max_value=7),))
    )
    monkeypatch.setattr(time, "monotonic", lambda: 10.0)

    def read(
        duration: float, transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        memory = ExportMemory()
        memory.apply(b"\0\0\x08\0P-51D\0\0\0\x14\0\x02\0\x03\0", received_at=10.0)
        assert observe(memory) is True
        return memory, 1

    monkeypatch.setattr(actions, "read_dcsbios", read)
    result = actions.execute(root, "P-51D", "LEVEL", "set_state", 3, True)
    assert sent == []
    assert result["confirmed"] is True
    assert result["sent"] is False
    assert result["before"] == result["observed"] == 3
    assert isinstance(result["verification"], str)
    assert "already" in result["verification"]


@pytest.mark.parametrize("outcome", ["sent", "failed", "changed"])
def test_release_reports_transport_attempt_separately_from_physical_outcome(
    profile: tuple[Path, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    root, sent = profile
    install(
        monkeypatch,
        control("PRESS", kind="momentary", inputs=(BiosInput(interface="set_state", max_value=1),)),
    )
    stop = threading.Event()
    monkeypatch.setattr(stop, "wait", lambda timeout: False)

    def send(identifier: str, wire: str) -> None:
        sent.append((identifier, wire))
        if wire == "0" and outcome == "failed":
            raise OSError("release transport failed")
        if wire == "1" and outcome == "changed":
            (root / "dcsctl/status.txt").write_text(
                "protocol=1\nsession=two\naircraft=P-51D\npaused=false\nmultiplayer=false\n"
            )

    monkeypatch.setattr(actions, "_send", send)
    result = actions.execute(root, "P-51D", "PRESS", "press", 1, True, stop)
    assert result["release_sent"] is (outcome == "sent")
    assert isinstance(result["release_status"], str)
    assert {
        "sent": "physical release unverified",
        "failed": "release attempted",
        "changed": "unavailable",
    }[outcome] in result["release_status"]
    assert isinstance(result["verification"], str)
    assert "unconfirmed" in result["verification"]


def test_release_refusal_retains_structured_uncertainty(
    profile: tuple[Path, list[tuple[str, str]]],
) -> None:
    root, sent = profile
    result: dict[str, JsonValue] = {"release_sent": False}
    actions._release(root, "P-51D", "previous-session", "PRESS", result)
    assert sent == []
    assert result["release_sent"] is False
    assert isinstance(result["verification"], str)
    assert "session changed" in result["verification"]
    assert "unconfirmed" in result["verification"]


@pytest.mark.parametrize(
    ("spec", "argument", "guidance"),
    [
        (BiosInput(interface="set_state", max_value=1), "bad", "integer"),
        (BiosInput(interface="set_state"), 1, "bound"),
        (BiosInput(interface="set_string"), 1, "text"),
        (BiosInput(interface="unknown"), "value", "unsupported"),
    ],
)
def test_rejected_argument_explains_how_to_correct_it(
    spec: BiosInput,
    argument: str | int,
    guidance: str,
) -> None:
    with pytest.raises(InvalidInputError) as error:
        actions._argument(spec, argument)
    assert guidance in str(error.value).casefold()


@pytest.mark.parametrize(
    ("interface", "argument", "guidance"),
    [("press", True, "binary"), ("missing", 1, "advertised"), ("set_state", 1, "press 1")],
)
def test_rejected_command_explains_supported_interface(
    interface: str,
    argument: str | int,
    guidance: str,
) -> None:
    item = control("RIO_TEST_BTN_A", inputs=(BiosInput(interface="set_state", max_value=1),))
    with pytest.raises(InvalidInputError) as error:
        actions._command(item, interface, argument)
    assert guidance in str(error.value).casefold()


def test_cancelled_command_explains_no_transmission(tmp_path: Path) -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError) as error:
        actions._session(tmp_path, "P-51D", "one", stop)
    assert "cancelled" in str(error.value).casefold()
    assert "before sending" in str(error.value).casefold()


def test_observed_value_without_receive_timestamp_cannot_confirm_or_send(
    profile: tuple[Path, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ExportMemory supports untimed writes; observation is not proof of freshness."""
    root, sent = profile
    output = BiosOutput(type="integer", address=20, mask=7, max_value=7)
    install(monkeypatch, control(outputs=(output,)))
    monkeypatch.setattr(time, "monotonic", lambda: 10.0)

    def read(
        duration: float, transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        memory = ExportMemory()
        memory.apply(b"\0\0\x08\0P-51D\0\0\0", received_at=10.0)
        memory.apply(b"\x14\0\x02\0\x03\0")
        assert output.read(memory) == 3
        assert memory.oldest_update(20, 2) is None
        assert observe(memory) is False
        return memory, 1

    monkeypatch.setattr(actions, "read_dcsbios", read)
    with pytest.raises(InvalidInputError, match="fresh"):
        actions.execute(root, "P-51D", "LEVEL", "set_state", 3, True)
    assert sent == []


@pytest.mark.parametrize("mode", [None, "XXjsonXX", "JSON"])
@pytest.mark.parametrize(
    "model",
    [
        BiosInput(interface="set_state", max_value=65535),
        BiosInput(interface="action", argument="é + 0"),
        BiosOutput(type="integer", address=65534, mask=65535, shift_by=15, max_value=65535),
        BiosOutput(type="string", address=0, max_length=4096, description="é + 0"),
    ],
)
def test_scalar_model_serialization_equivalence_domain(
    model: BiosInput | BiosOutput,
    mode: str | None,
) -> None:
    """No Python-only scalar encodings or custom serializers distinguish these modes."""
    fields = type(model).model_json_schema()["properties"]
    for field in fields.values():
        variants = field.get("anyOf", [field])
        assert all(variant["type"] in {"string", "integer", "null"} for variant in variants)
    assert not type(model).__pydantic_decorators__.field_serializers
    assert not type(model).__pydantic_decorators__.model_serializers
    json_value = model.model_dump(mode="json")
    assert model.__pydantic_serializer__.to_python(model, mode=mode) == json_value


def test_ascii_codec_case_is_identical_for_every_valid_wire_character() -> None:
    assert codecs.lookup("ascii") is codecs.lookup("ASCII")
    alphabet = "".join(chr(value) for value in range(128))
    assert alphabet.encode("ascii") == alphabet.encode("ASCII") == bytes(range(128))
