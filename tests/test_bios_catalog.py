# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic installed definitions and replayed snapshots; no proprietary fixtures."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from dcsctl.adapters import bios
from dcsctl.core.bios_catalog import BiosOutput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError, NotFoundError


@pytest.mark.parametrize(
    ("case", "ready"),
    [
        ("missing", False),
        ("stale", False),
        ("wrong_value", False),
        ("fresh", True),
        ("unobserved", False),
    ],
)
def test_wait_for_fields_requires_fresh_expected_output(
    definitions: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    ready: bool,
) -> None:
    memory = ExportMemory()
    memory.apply(b"\0\0\x08\0TEST\0\0\0\0", received_at=10)
    if case != "unobserved":
        memory.apply(b"\x14\0\x02\0\xa0\0", received_at=8 if case == "stale" else 10)
    monkeypatch.setattr("dcsctl.adapters.bios.time.monotonic", lambda: 10.1)
    monkeypatch.setattr(bios, "bridge_status", lambda _: {"session": "one"})

    def read(
        seconds: float, transport: str, predicate: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        assert predicate(memory) is ready
        return memory, 1

    monkeypatch.setattr(bios, "read_dcsbios", read)
    field = "MISSING" if case == "missing" else "LEVEL"
    report = bios.snapshot(
        definitions.parents[3],
        "TEST",
        [field],
        wait_for_fields=True,
        expected_values={field: 4 if case == "wrong_value" else 5},
    )
    assert report["aircraft"] == "TEST"


def test_wait_for_string_output_and_no_expectation(
    definitions: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = ExportMemory()
    memory.apply(b"\0\0\x08\0TEST\0\0\0\0", received_at=10)
    monkeypatch.setattr("dcsctl.adapters.bios.time.monotonic", lambda: 10.1)
    monkeypatch.setattr(bios, "bridge_status", lambda _: {"session": "one"})

    def read(
        seconds: float, transport: str, predicate: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        assert predicate(memory)
        return memory, 1

    monkeypatch.setattr(bios, "read_dcsbios", read)
    report = bios.snapshot(definitions.parents[3], "TEST", ["_ACFT_NAME"], wait_for_fields=True)
    assert report["aircraft"] == "TEST"


@pytest.fixture
def definitions(tmp_path: Path) -> Path:
    folder = bios.definitions(tmp_path)
    folder.mkdir(parents=True)
    documents = {
        "AircraftAliases": {"TEST": ["Test"]},
        "MetadataStart": {
            "Metadata": {
                "_ACFT_NAME": {
                    "identifier": "_ACFT_NAME",
                    "outputs": [{"type": "string", "address": 0, "max_length": 8}],
                }
            }
        },
        "MetadataEnd": {},
        "Test": {
            "Panel": {
                "LEVEL": {
                    "identifier": "LEVEL",
                    "description": "Synthetic dimmer",
                    "inputs": [{"interface": "set_state", "max_value": 7}],
                    "outputs": [{"type": "integer", "address": 20, "mask": 224, "shift_by": 5}],
                    "upstream_documentation": "ignored documentation only",
                }
            }
        },
    }
    for name, doc in documents.items():
        (folder / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
    return folder


def test_installed_addresses_and_masks_are_used(definitions: Path) -> None:
    catalog = bios.load_catalog(definitions, "TEST")
    field = catalog.control("LEVEL")
    assert field is not None
    memory = ExportMemory()
    assert field.outputs[0].read(memory) is None
    memory.apply(b"\x14\0\x02\0\xa0\0", received_at=10)
    assert field.outputs[0].read(memory) == 5
    assert field.inputs[0].max_value == 7
    assert len(catalog.definition_hashes["Test"]) == 64
    assert catalog.control("UNKNOWN") is None


@pytest.mark.parametrize("name", ["../outside", "..", "C:secret", "a/b", "a\\b", ""])
def test_module_names_cannot_escape(definitions: Path, name: str) -> None:
    (definitions / "AircraftAliases.json").write_text(json.dumps({"TEST": [name]}))
    with pytest.raises(InvalidInputError):
        bios.load_catalog(definitions, "TEST")


def test_unknown_aircraft_and_missing_definition(definitions: Path) -> None:
    with pytest.raises(NotFoundError):
        bios.load_catalog(definitions, "UNKNOWN")
    (definitions / "Test.json").unlink()
    with pytest.raises(NotFoundError):
        bios.load_catalog(definitions, "TEST")


@pytest.mark.parametrize(
    "document",
    [
        "[]",
        "{",
        '{"Panel":[]}',
        '{"Panel":{"X":7}}',
        '{"Panel":{"X":{"identifier":"X","outputs":[1]}}}',
        '{"Panel":{"X":{"identifier":"X","outputs":"bad"}}}',
        '{"Panel":{"X":{"identifier":"X","outputs":[{"type":"code"}]}}}',
    ],
)
def test_bad_definition_shapes_are_refused(definitions: Path, document: str) -> None:
    (definitions / "Test.json").write_text(document)
    with pytest.raises(InvalidInputError):
        bios.load_catalog(definitions, "TEST")


def test_aliases_are_bounded_and_typed(definitions: Path) -> None:
    (definitions / "AircraftAliases.json").write_text('{"TEST":[1]}')
    with pytest.raises(InvalidInputError):
        bios.load_catalog(definitions, "TEST")


def test_duplicate_identifiers_are_refused(definitions: Path) -> None:
    (definitions / "MetadataEnd.json").write_text('{"Metadata":{"X":{"identifier":"LEVEL"}}}')
    with pytest.raises(InvalidInputError, match="Ambiguous"):
        bios.load_catalog(definitions, "TEST")


def test_definition_size_limit(definitions: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bios, "MAX_DEFINITION_BYTES", 2)
    with pytest.raises(InvalidInputError, match="size limit"):
        bios.load_catalog(definitions, "TEST")


@pytest.mark.parametrize(
    "fields",
    [
        {"type": "integer", "address": 1},
        {"type": "string", "address": 65534, "max_length": 4},
        {"type": "integer", "address": 0, "mask": 0},
        {"type": "integer", "address": 0, "mask": 1, "shift_by": 3},
    ],
)
def test_field_ranges_are_validated(fields: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"output|mask"):
        BiosOutput.model_validate(fields)


@pytest.mark.parametrize(("age", "expected"), [(0.1, "fresh"), (2.0, "stale")])
def test_snapshot_freshness_and_unknown_fields(
    definitions: Path,
    monkeypatch: pytest.MonkeyPatch,
    age: float,
    expected: str,
) -> None:
    memory = ExportMemory()
    memory.apply(b"\0\0\x06\0TEST\0\0\x14\0\x02\0\xa0\0", received_at=10)
    monkeypatch.setattr(bios, "read_dcsbios", lambda *args: (memory, 1))
    monkeypatch.setattr(bios, "bridge_status", lambda path: {"session": "one"})
    monkeypatch.setattr("dcsctl.adapters.bios.time.monotonic", lambda: 10 + age)
    result = bios.snapshot(definitions.parents[3], "TEST", ["LEVEL", "UNKNOWN"])
    assert result["fields"] == {
        "LEVEL": {"state": expected, "value": 5, "description": "", "age_seconds": age},
        "UNKNOWN": {"state": "unsupported", "value": None},
    }


def test_session_change_invalidates_values(
    definitions: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = ExportMemory()
    memory.apply(b"\x14\0\x02\0\xa0\0", received_at=10)
    states = iter([{"session": "one"}, {"session": "two"}])
    monkeypatch.setattr(bios, "bridge_status", lambda path: next(states))
    monkeypatch.setattr(bios, "read_dcsbios", lambda *args: (memory, 1))
    result = bios.snapshot(definitions.parents[3], "TEST", ["LEVEL"])
    assert result["state"] == "session_mismatch"
    assert isinstance(result["fields"], dict)
    assert isinstance(result["fields"]["LEVEL"], dict)
    assert result["fields"]["LEVEL"]["value"] is None


def test_missing_aircraft_invalidates_fresh_control_bytes(
    definitions: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = ExportMemory()
    memory.apply(b"\x14\0\x02\0\xa0\0", received_at=10)
    monkeypatch.setattr(bios, "bridge_status", lambda path: {"session": "one"})
    monkeypatch.setattr(bios, "read_dcsbios", lambda *args: (memory, 1))
    monkeypatch.setattr("dcsctl.adapters.bios.time.monotonic", lambda: 10.1)
    result = bios.snapshot(definitions.parents[3], "TEST", ["LEVEL"])
    assert result["state"] == "session_mismatch"
    assert result["fields"] == {
        "LEVEL": {"state": "session_mismatch", "value": None, "description": "", "age_seconds": 0.1}
    }
