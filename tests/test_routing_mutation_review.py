# SPDX-License-Identifier: GPL-3.0-or-later
"""User-visible catalogue and routing contracts with real definitions/status files."""

import json
import threading
from pathlib import Path
from typing import Any
from unittest.mock import create_autospec

import pytest

from dcsctl.adapters import bios, catalog_actions
from dcsctl.adapters import command_chat as chat
from dcsctl.adapters import native_commands as native
from dcsctl.adapters.actions import set_gear
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = bios.definitions(tmp_path)
    folder.mkdir(parents=True)
    controls = {
        "LIGHT_CONTROL": {
            "identifier": "LIGHT_CONTROL",
            "description": "Cockpit Light",
            "inputs": [
                {"interface": "set_state", "max_value": 7},
                {"interface": "fixed_step"},
                {"interface": "action", "argument": "TOGGLE"},
            ],
        },
        "BUTTON": {
            "identifier": "BUTTON",
            "description": "Test button",
            "inputs": [{"interface": "set_state", "max_value": 1}],
        },
    }
    for name, data in {
        "AircraftAliases": {a: ["Test"] for a in catalog_actions.AIRCRAFT},
        "Test": {"Panel": controls},
        "MetadataStart": {},
        "MetadataEnd": {},
    }.items():
        (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "dcsctl").mkdir()
    for aircraft in native.SUPPORTED:
        (tmp_path / f"dcsctl/catalog-{aircraft}.tsv").write_text(
            f"1\tone\t{aircraft}\nd11\tAir Brake\tSystems\t\n"
            "d12\tToggle Air Brake\tSystems\t\naxis_a1\tRadar Slew\tSystems\t\n"
            "d13\tBlocked\tSystems\tcockpit device required\n",
            encoding="utf-8",
        )
    source = tmp_path / "Mods/aircraft/F14/Cockpit/command_defs.lua"
    source.parent.mkdir(parents=True)
    source.write_text("PROXY_Jester_silent = 10010,")
    monkeypatch.setattr(native, "find_install", type("Install", (), {"path": str(tmp_path)}))
    ownship(tmp_path, "P-51D")
    return tmp_path


def ownship(root: Path, aircraft: str) -> None:
    (root / "dcsctl/status.txt").write_text(
        f"protocol=1\nsession=one\naircraft={aircraft}\npaused=false\nmultiplayer=false\n"
    )


def test_names_share_one_canonical_form_without_merging_unrelated_unicode() -> None:
    assert chat.normalized("  RaDaR__Slew  ") == "radar slew"
    assert chat.normalized("ß") != chat.normalized("SS")


def test_aircraft_prefixes_are_unambiguous_regardless_of_sort_order() -> None:
    # Equivalence of the five sort mutations relies on this catalogue invariant.
    names = catalog_actions.AIRCRAFT | native.FC3
    assert all(" " not in name for name in names)
    for name in names:
        for query in (name, name + " lights"):
            assert [n for n in names if query == n or query.startswith(n + " ")] == [name]


@pytest.mark.parametrize(
    ("text", "guidance"),
    [
        ("set unknown to 1", "exact, unique control"),
        ("axis", "axis <exact name>"),
        ("axis unknown 0", "Unknown or ambiguous axis"),
        ("jester", "jester <exact name or ID>"),
        ("jester unknown 0", "unknown or ambiguous"),
        ("do", "do <exact native command"),
    ],
)
def test_refused_commands_offer_actionable_guidance(
    profile: Path, text: str, guidance: str
) -> None:
    ownship(profile, "F-14B")
    settings = ChatSettings(dcs_dir=str(profile), allow_commands=True)
    with pytest.raises(InvalidInputError, match=guidance):
        chat.try_reply(settings, text, threading.Event())
    assert not (profile / "dcsctl/request.txt").exists()


@pytest.mark.parametrize(
    ("text", "identifier", "interface", "value"),
    [
        ("SET COCKPIT LIGHT TO 7", "LIGHT_CONTROL", "set_state", "7"),
        ("COMMAND LIGHT_CONTROL SET_STATE 7", "LIGHT_CONTROL", "set_state", "7"),
        ("INCREASE LIGHT CONTROL", "LIGHT_CONTROL", "fixed_step", "INC"),
        ("DECREASE cockpit light", "LIGHT_CONTROL", "fixed_step", "DEC"),
        ("TOGGLE LIGHT_CONTROL", "LIGHT_CONTROL", "action", "TOGGLE"),
        ("PRESS button", "BUTTON", "press", "1"),
    ],
)
def test_bios_route_preserves_identity_authority_and_cancel_token(  # noqa: PLR0917 - parameter matrix
    profile: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    identifier: str,
    interface: str,
    value: str,
) -> None:
    executor = create_autospec(
        catalog_actions.execute, return_value={"verification": "unverified", "release_sent": False}
    )
    monkeypatch.setattr(catalog_actions, "execute", executor)
    stop = threading.Event()
    result = chat.try_reply(ChatSettings(dcs_dir=str(profile), allow_commands=True), text, stop)
    executor.assert_called_once_with(
        profile, "P-51D", identifier, interface, value, True, stop, expected_session="one"
    )
    assert "Release command sent" not in str(result)
    assert str(result).endswith("unverified.")


@pytest.mark.parametrize(
    ("aircraft", "text", "kind", "identifier", "value"),
    [
        ("F-15C", "DO air brake", "key", "d11", None),
        ("P-51D", "do AIR_BRAKE", "key", "d11", None),
        ("F-15C", "Toggle Air Brake", "key", "d12", None),
        ("F-15C", "AXIS radar_slew -0.25", "axis", "axis_a1", -0.25),
        ("F-14B", "JESTER silent 0.25", "jester", "10010", 0.25),
        ("F-14B", "jester 10010 -0.5", "jester", "10010", -0.5),
    ],
)
def test_native_routes_preserve_all_dispatch_arguments(  # noqa: PLR0917 - parameter matrix
    profile: Path,
    monkeypatch: pytest.MonkeyPatch,
    aircraft: str,
    text: str,
    kind: str,
    identifier: str,
    value: float | None,
) -> None:
    ownship(profile, aircraft)
    attribute = {"key": "execute", "axis": "execute_axis", "jester": "execute_jester"}[kind]
    executor = create_autospec(getattr(native, attribute), return_value="sent unverified")
    monkeypatch.setattr(native, attribute, executor)
    stop = threading.Event()
    assert (
        chat.try_reply(ChatSettings(dcs_dir=str(profile), allow_commands=True), text, stop)
        == "sent unverified"
    )
    args: list[Any] = [profile, aircraft, identifier]
    if value is not None:
        args.append(value)
    executor.assert_called_once_with(*args, True, stop, expected_session="one")


def test_fc3_gear_route_preserves_state_and_permission(
    profile: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ownship(profile, "Su-27")
    executor = create_autospec(set_gear, return_value={"reason": "verified", "confirmed": True})
    monkeypatch.setattr(chat, "set_gear", executor)
    stop = threading.Event()
    chat.try_reply(
        ChatSettings(dcs_dir=str(profile), allow_commands=True, router="needle"), "gear up", stop
    )
    executor.assert_called_once_with(
        profile, "up", True, stop, expected_session="one", aircraft="Su-27"
    )


@pytest.mark.parametrize(
    ("aircraft", "router"), [("", "needle"), ("F-15C", "needle"), ("Su-27", "relay")]
)
def test_legacy_gear_routing_bypasses_new_executor(
    profile: Path, aircraft: str, router: str
) -> None:
    ownship(profile, aircraft)
    settings = ChatSettings.model_validate(
        {"dcs_dir": str(profile), "allow_commands": True, "router": router}
    )
    assert chat.try_reply(settings, "gear up", threading.Event()) is None


def test_no_ownship_and_conversation_remain_backend_text(profile: Path) -> None:
    (profile / "dcsctl/status.txt").write_text("session=one\n")
    settings = ChatSettings(dcs_dir=str(profile), router="needle", allow_commands=True)
    assert chat.try_reply(settings, "gear down", threading.Event()) is None
    for question in ("DO YOU know the checklist?", "Do We have fuel?", "do I need flaps?"):
        assert chat.try_reply(settings, question, threading.Event()) is None


def test_catalogue_browsing_preserves_query_and_interface_guidance(profile: Path) -> None:
    settings = ChatSettings(dcs_dir=str(profile))
    result = str(chat.try_reply(settings, "commands", threading.Event()))
    assert "LIGHT_CONTROL: Cockpit Light (set_state 0..7, fixed_step, action TOGGLE)" in result
    assert "do Air Brake\n" in result
    assert "axis Radar Slew <value -1..1>" in result
    assert "do Blocked [unavailable: cockpit device required]" in result
    filtered = str(chat.try_reply(settings, "commands F-15C AIR_BRAKE", threading.Event()))
    assert "F-15C: 2 matching commands" in filtered
    assert "Radar Slew" not in filtered
    other = str(chat.try_reply(settings, "commands F-14B silent", threading.Event()))
    assert "jester silent <value -1..1>" in other


def test_catalogue_shows_at_most_twenty_results(profile: Path) -> None:
    (profile / "dcsctl/catalog-F-15C.tsv").write_text(
        "1\tone\tF-15C\n" + "".join(f"d{i}\tControl{i}\tSystems\t\n" for i in range(25))
    )
    result = chat.listing(profile, "F-15C")
    assert "25 matching commands" in result
    assert len([line for line in result.splitlines() if line.startswith("do ")]) == 20
    assert "do Control19\n" in result
    assert "do Control20\n" not in result


def test_incomplete_native_request_is_rejected_without_crashing(profile: Path) -> None:
    settings = ChatSettings(dcs_dir=str(profile), allow_commands=True)
    with pytest.raises(InvalidInputError):
        chat.try_reply(settings, "do", threading.Event())


def test_button_release_message_never_claims_physical_release(
    profile: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = create_autospec(
        catalog_actions.execute, return_value={"verification": "unverified", "release_sent": True}
    )
    monkeypatch.setattr(catalog_actions, "execute", executor)
    result = chat.try_reply(
        ChatSettings(dcs_dir=str(profile), allow_commands=True), "press BUTTON", threading.Event()
    )
    assert "Release command sent; physical release unverified." in str(result)
