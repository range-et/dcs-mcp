# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression checks discovered by mutation testing, using real boundary models/files."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import JsonValue

from dcsctl.adapters import catalog_actions, native_commands
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError


def status(root: Path, *, aircraft: str = "P-51D", session: str = "one") -> None:
    folder = root / "dcsctl"
    folder.mkdir(exist_ok=True)
    (folder / "status.txt").write_text(
        f"protocol=1\nsession={session}\naircraft={aircraft}\npaused=false\nmultiplayer=false\n"
    )


@pytest.mark.parametrize(
    ("interface", "argument", "expected"),
    [
        ("set_state", 0, "0"),
        ("set_state", "0", "0"),
        ("set_state", "+7", "7"),
        ("variable_step", "-7", "-7"),
        ("variable_step", "0", "+0"),
    ],
)
def test_numeric_text_and_zero_preserve_interface_semantics(
    interface: str,
    argument: str | int,
    expected: str,
) -> None:
    assert (
        catalog_actions._argument(BiosInput(interface=interface, max_value=7), argument) == expected
    )


@pytest.mark.parametrize("argument", [-1, "-1", -7, "-7"])
def test_absolute_state_never_accepts_relative_negative_values(argument: str | int) -> None:
    with pytest.raises(InvalidInputError, match=r"outside.*bounds"):
        catalog_actions._argument(BiosInput(interface="set_state", max_value=7), argument)


def test_session_guard_uses_the_supplied_profile_and_aircraft(tmp_path: Path) -> None:
    status(tmp_path)
    catalog_actions._session(tmp_path, "P-51D", "one", threading.Event())
    with pytest.raises(InvalidInputError, match="matching live"):
        catalog_actions._session(tmp_path, "F-14B", "one", threading.Event())


@pytest.mark.parametrize(
    ("aircraft", "session", "released"),
    [
        ("P-51D", "one", True),
        ("P-51D", "two", False),
        ("F-14B", "one", False),
    ],
)
def test_release_requires_each_identity_dimension_independently(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    aircraft: str,
    session: str,
    released: bool,
) -> None:
    status(tmp_path, aircraft=aircraft, session=session)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(catalog_actions, "_send", lambda ident, wire: sent.append((ident, wire)))
    result: dict[str, JsonValue] = {"release_sent": False}
    catalog_actions._release(tmp_path, "P-51D", "one", "BUTTON", result)
    assert result["release_sent"] is released
    assert sent == ([("BUTTON", "0")] if released else [])


@pytest.mark.parametrize(
    ("name_age", "control_age", "accepted"),
    [
        (0.0, 1.1, False),
        (1.1, 0.0, False),
        (0.0, 1.0, True),
        (1.0, 0.0, True),
    ],
)
def test_identity_and_control_freshness_are_independent_at_boundary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name_age: float,
    control_age: float,
    accepted: bool,
) -> None:
    status(tmp_path)
    output = BiosOutput(type="integer", address=20, mask=7, max_value=7)
    control = BiosControl(
        identifier="LEVEL",
        module="Test",
        category="Panel",
        description="Level",
        inputs=(BiosInput(interface="set_state", max_value=7),),
        outputs=(output,),
    )
    name = BiosControl(
        identifier="_ACFT_NAME",
        module="Test",
        category="Metadata",
        description="Name",
        inputs=(),
        outputs=(BiosOutput(type="string", address=0, max_length=8),),
    )
    catalog = BiosCatalog(
        aircraft="P-51D", modules=("Test",), controls=(control, name), definition_hashes={}
    )
    monkeypatch.setattr(time, "monotonic", lambda: 10.0)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(catalog_actions, "_send", lambda ident, wire: sent.append((ident, wire)))
    memory = ExportMemory()
    memory.apply(b"\0\0\x08\0P-51D\0\0\0", received_at=10 - name_age)
    memory.apply(b"\x14\0\x02\0\x03\0", received_at=10 - control_age)

    def read(
        seconds: float, transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        assert seconds == 3
        assert transport == "tcp"
        assert observe(memory) is accepted
        return memory, 1

    monkeypatch.setattr(catalog_actions, "read_dcsbios", read)
    result: dict[str, JsonValue] = {
        "confirmed": False,
        "sent": False,
        "observed": None,
        "before": None,
    }
    if accepted:
        catalog_actions._verified_send(
            tmp_path, catalog, control, output, "3", "one", threading.Event(), 3, result
        )
        assert result["confirmed"] is True
        assert result["before"] == 3
        assert result["observed"] == 3
    else:
        with pytest.raises(InvalidInputError, match="No fresh"):
            catalog_actions._verified_send(
                tmp_path, catalog, control, output, "3", "one", threading.Event(), 3, result
            )
    assert sent == []


@pytest.mark.parametrize("axis", [False, True])
def test_native_command_preserves_profile_aircraft_and_session_on_send(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    axis: bool,
) -> None:
    status(tmp_path, aircraft="F-15C")
    identifier = "axis_B1" if axis else "B1"
    expected_wire = "axis axis_B1_0.250000" if axis else "bind B1"
    (tmp_path / "dcsctl/catalog-F-15C.tsv").write_text(
        f"1\tone\tF-15C\n{identifier}\tSwitch\tPanel\t\n"
    )
    calls: list[str] = []
    stop = threading.Event()

    def send(root: Path, wire: str, *, expected_session: str | None = None) -> int:
        assert root == tmp_path
        assert wire == expected_wire
        assert expected_session == "one"
        calls.append(wire)
        return 7

    def wait(root: Path, session: str, seq: int, prefix: str, event: threading.Event) -> str:
        assert (root, session, seq, prefix, event) == (
            tmp_path,
            "one",
            7,
            expected_wire + " sent",
            stop,
        )
        return prefix

    monkeypatch.setattr(native_commands, "send_request", send)
    monkeypatch.setattr(native_commands, "_wait", wait)
    if axis:
        reply = native_commands.execute_axis(
            tmp_path, "F-15C", identifier, 0.25, True, stop, expected_session="one"
        )
    else:
        reply = native_commands.execute(
            tmp_path, "F-15C", identifier, True, stop, expected_session="one"
        )
    assert calls == [expected_wire]
    assert "effect unverified" in reply
