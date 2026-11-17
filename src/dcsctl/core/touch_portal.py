# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect Touch Portal page data and repair known DCS-COINS schema mistakes.

No actions are executed. The caller must back up and close Touch Portal before saving.
"""

from copy import deepcopy
from typing import Any

from dcsctl.core.errors import InvalidInputError

PLUGIN = "Munt.G_DCS-COINS"
DIMMERS = ("instrument", "console", "indexer")


def _buttons(page: dict[str, Any]) -> list[dict[str, Any]]:
    rows = page.get("BUTTONS")
    if not isinstance(rows, list) or len(rows) > 100:
        raise InvalidInputError("Unsupported Touch Portal page grid.")
    result = []
    for row in rows:
        if not isinstance(row, list) or len(row) > 100:
            raise InvalidInputError("Unsupported Touch Portal page row.")
        for button in row:
            if not isinstance(button, dict):
                raise InvalidInputError("Unsupported Touch Portal button.")
            result.append(button)
    return result


def _definitions(plugin: dict[str, Any], kind: str) -> dict[str, dict[str, Any]]:
    return {
        item["id"]: item
        for category in plugin.get("categories", [])
        for item in category.get(kind, [])
    }


def audit_page(page: dict[str, Any], plugin: dict[str, Any]) -> dict[str, Any]:
    actions = _definitions(plugin, "actions")
    events = _definitions(plugin, "events")
    problems: list[dict[str, str]] = []
    keys: set[str] = set()
    count = 0
    for button in _buttons(page):
        if not button:
            continue
        count += 1
        for phase in ("A", "C", "E"):
            for item in button.get(phase, []):
                kind = item.get("KEY_TYPE")
                if (
                    kind == "PLUGIN_ACTION"
                    and item.get("kPID") == PLUGIN
                    and item.get("kID") not in actions
                ):
                    problems.append({"button": button.get("T", ""), "problem": "unknown action"})
                if (
                    kind == "PLUGIN_EVENT"
                    and item.get("kVSI", "").startswith("mgdc_")
                    and item.get("kID") not in events
                ):
                    problems.append({"button": button.get("T", ""), "problem": "invalid event ID"})
                if kind == "KEY_PRESS_ACTION_V2":
                    keys.update(item.get("KEY_KEYCODES", []))
    return {"buttons": count, "problems": problems, "keyboard_keys": sorted(keys)}


def _condition(state: str, value: str) -> dict[str, Any]:
    return {
        "KEY_TYPE": "EXTENDED_IF_STATEMENT",
        "kIEn": True,
        "kL": [
            {
                "val": value,
                "vari": state,
                "cmp": 0,
                "lc": 0,
                "varc": "${value:" + state + "}",
                "varp": state,
            }
        ],
    }


def repair_page(page: dict[str, Any], plugin: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Copy data, repair event IDs, and gate three dimmers on actual BIOS state.

    A second invocation produces identical data. Unknown action flows are refused.
    Layout, images, bindings outside the three dimmers, and plugin files are untouched.
    """
    repaired = deepcopy(page)
    events = _definitions(plugin, "events")
    states = _definitions(plugin, "states")
    actions = _definitions(plugin, "actions")
    notes: list[str] = []
    for button in _buttons(repaired):
        for event in button.get("E", []):
            if (
                event.get("KEY_TYPE") == "PLUGIN_EVENT"
                and "kID" not in event
                and event.get("kPID") in events
            ):
                event["kID"] = event.pop("kPID")
                notes.append(f"event ID: {button.get('T', '')}")
        flow = button.get("A", [])
        for dimmer in DIMMERS:
            identifier = f"mgdc_f-14_ac_plt_light_intent_{dimmer}"
            commands = [
                a
                for a in flow
                if a.get("KEY_TYPE") == "PLUGIN_ACTION"
                and a.get("kID") == identifier
                and a.get("kPID") == PLUGIN
            ]
            if not commands:
                continue
            values = {a["kVals"][0]["VAL"]: a for a in commands}
            state = f"mgdc_f-14_st_plt_light_intent_{dimmer}"
            connected = "mgdc_f-14_st_aircraft_connection"
            if (
                len(commands) != 2
                or set(values) != {"0", "8"}
                or state not in states
                or connected not in states
                or identifier not in actions
            ):
                raise InvalidInputError("Unrecognized DCS-COINS dimmer flow; no repair generated.")
            allowed = {
                "PLUGIN_ACTION",
                "LOGIC_IF_ACTION",
                "EXTENDED_IF_STATEMENT",
                "SET_CUSTOM_STATE_ACTION",
                "LOGIC_ELSE_ACTION",
                "LOGIC_IF_END_ACTION",
            }
            if any(a.get("KEY_TYPE") not in allowed for a in flow):
                raise InvalidInputError("Dimmer has unrelated actions; review it manually.")
            if any(a.get("KEY_TYPE") == "PLUGIN_ACTION" and a not in commands for a in flow):
                raise InvalidInputError("Dimmer has unrelated plugin commands.")
            end = {"KEY_TYPE": "LOGIC_IF_END_ACTION", "kIEn": True}
            new_flow = [
                _condition(connected, "ON"),
                _condition(state, "0"),
                values["8"],
                {"KEY_TYPE": "LOGIC_ELSE_ACTION", "kIEn": True},
                values["0"],
                deepcopy(end),
                deepcopy(end),
            ]
            if flow != new_flow:
                button["A"] = new_flow
                notes.append(f"BIOS-state dimmer: {dimmer}")
    return repaired, notes
