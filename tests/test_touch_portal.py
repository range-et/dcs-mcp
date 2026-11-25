# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic page fixtures; never copy the owner's page assets into tests."""

from copy import deepcopy
from typing import Any

import pytest

from dcsctl.core.errors import InvalidInputError
from dcsctl.core.touch_portal import PLUGIN, audit_page, repair_page


@pytest.fixture
def fixture() -> tuple[dict[str, Any], dict[str, Any]]:
    action = "mgdc_f-14_ac_plt_light_intent_console"
    event = "mgdc_test_event"
    plugin = {
        "categories": [
            {
                "actions": [{"id": action}],
                "events": [{"id": event}],
                "states": [
                    {"id": "mgdc_f-14_st_plt_light_intent_console"},
                    {"id": "mgdc_f-14_st_aircraft_connection"},
                ],
            }
        ]
    }
    page = {
        "BUTTONS": [
            [
                {
                    "T": "Console",
                    "image": "unchanged.png",
                    "A": [
                        {
                            "KEY_TYPE": "PLUGIN_ACTION",
                            "kPID": PLUGIN,
                            "kID": action,
                            "kVals": [{"VAL": v}],
                        }
                        for v in ("8", "0")
                    ],
                    "E": [{"KEY_TYPE": "PLUGIN_EVENT", "kPID": event, "kVSI": "mgdc_state"}],
                }
            ]
        ],
        "unknown_future_field": [1, 2],
    }
    return page, plugin


def test_repairs_and_preserves_with_idempotence(
    fixture: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    page, plugin = fixture
    original = deepcopy(page)
    assert len(audit_page(page, plugin)["problems"]) == 1
    result, notes = repair_page(page, plugin)
    assert page == original
    assert len(notes) == 2
    assert audit_page(result, plugin)["problems"] == []
    assert result["unknown_future_field"] == page["unknown_future_field"]
    button = result["BUTTONS"][0][0]
    assert button["image"] == "unchanged.png"
    flow = button["A"]
    assert flow[0]["kL"][0]["vari"] == "mgdc_f-14_st_aircraft_connection"
    assert flow[1]["kL"][0]["vari"] == "mgdc_f-14_st_plt_light_intent_console"
    assert flow[2]["kVals"][0]["VAL"] == "8"
    assert flow[4]["kVals"][0]["VAL"] == "0"
    assert repair_page(result, plugin) == (result, [])


def test_unknown_commands_are_refused(fixture: tuple[dict[str, Any], dict[str, Any]]) -> None:
    page, plugin = fixture
    page["BUTTONS"][0][0]["A"].append({"KEY_TYPE": "RUN_ACTION"})
    with pytest.raises(InvalidInputError, match="unrelated"):
        repair_page(page, plugin)


def test_empty_buttons_are_not_counted(fixture: tuple[dict[str, Any], dict[str, Any]]) -> None:
    page, plugin = fixture
    page["BUTTONS"][0].append({})
    assert audit_page(page, plugin)["buttons"] == 1


def test_unrecognized_dimmer_values_and_extra_plugin_actions_refused(
    fixture: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    page, plugin = fixture
    page["BUTTONS"][0][0]["A"][0]["kVals"][0]["VAL"] = "7"
    with pytest.raises(InvalidInputError, match="Unrecognized"):
        repair_page(page, plugin)
    page["BUTTONS"][0][0]["A"][0]["kVals"][0]["VAL"] = "8"
    page["BUTTONS"][0][0]["A"].append({"KEY_TYPE": "PLUGIN_ACTION", "kID": "other"})
    with pytest.raises(InvalidInputError, match="unrelated plugin"):
        repair_page(page, plugin)


@pytest.mark.parametrize("rows", [None, {}, [1], [[1]], [[]] * 101])
def test_unsupported_grid_is_refused(rows: Any) -> None:
    with pytest.raises(InvalidInputError):
        audit_page({"BUTTONS": rows}, {})


def test_audit_unknown_action_and_keyboard(fixture: tuple[dict[str, Any], dict[str, Any]]) -> None:
    page, plugin = fixture
    button = page["BUTTONS"][0][0]
    button["C"] = [
        {"KEY_TYPE": "KEY_PRESS_ACTION_V2", "KEY_KEYCODES": ["F1|112|1|0|0"]},
        {"KEY_TYPE": "PLUGIN_ACTION", "kID": "missing", "kPID": PLUGIN},
    ]
    result = audit_page(page, plugin)
    assert result["keyboard_keys"] == ["F1|112|1|0|0"]
    assert len(result["problems"]) == 2
