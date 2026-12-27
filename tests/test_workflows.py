# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for aircraft workflow registry, control/keybind hydration, and LFM/MCP flow."""

import json
import threading
from pathlib import Path

import pytest

from dcsctl.adapters import (
    catalog_tools,
    command_completion,
    dcs_tools,
    mission_tools,
    sim_assistant,
    slash_commands,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.workflows import (
    family_for_aircraft,
    find_workflow_spec,
    list_workflow_specs,
)


def test_workflow_registry_covers_flight_and_combat_protocols() -> None:
    assert family_for_aircraft("f-14") == "F-14B"
    assert family_for_aircraft("f18") == "FA-18C_hornet"
    assert family_for_aircraft("hornet") == "FA-18C_hornet"
    assert family_for_aircraft("Su-27") == "F-15C"
    assert family_for_aircraft("TF-51D") == "P-51D"
    assert family_for_aircraft("") == ""

    all_specs = list_workflow_specs()
    assert len(all_specs) == 74
    assert {w.workflow_id for w in list_workflow_specs("A-4E-C")} == {
        "cold_start",
        "takeoff",
        "landing",
        "carrier_launch",
        "air_to_ground",
        "weapons_attack",
        "aar_refuel",
        "navigation_ils",
        "emergency_eject",
    }
    assert {w.workflow_id for w in list_workflow_specs("F-22A")} == {
        "cold_start",
        "takeoff",
        "landing",
        "radar_lock",
        "air_to_ground",
        "aar_refuel",
        "engine_power",
        "navigation_ils",
        "emergency_eject",
    }
    assert {w.workflow_id for w in list_workflow_specs("F-15C")} == {
        "cold_start",
        "takeoff",
        "landing",
        "radar_lock",
        "waypoint_flight",
        "aar_refuel",
        "engine_power",
        "defensive_ecm",
        "emergency_eject",
    }
    assert {w.workflow_id for w in list_workflow_specs("F-14B")} == {
        "cold_start",
        "carrier_launch",
        "landing",
        "radar_lock",
        "takeoff",
        "engine_power",
        "air_to_ground",
        "tgp_lgb",
        "defensive_ecm",
        "navigation_ils",
        "aar_refuel",
        "emergency_eject",
    }
    assert {w.workflow_id for w in list_workflow_specs("FA-18C_hornet")} == {
        "cold_start",
        "takeoff",
        "carrier_launch",
        "landing",
        "radar_lock",
        "air_to_ground",
        "tgp_lgb",
        "sead_antiship",
        "defensive_ecm",
        "aar_refuel",
        "navigation_ils",
        "emergency_eject",
    }
    assert {w.workflow_id for w in list_workflow_specs("P-51D")} == {
        "cold_start",
        "takeoff",
        "landing",
        "weapons_attack",
        "engine_power",
        "air_to_ground",
        "navigation_ils",
        "emergency_eject",
    }

    for query, ac, expected in (
        ("lock on an enemy", "F-15C", "radar_lock"),
        ("how do I lock a bandit in BVR?", "F-14B", "radar_lock"),
        ("carrier catapult salute", "f-14", "carrier_launch"),
        ("cold start sequence", "F-15C", "cold_start"),
        ("case 1 recovery landing", "F-14B", "landing"),
        ("hornet carrier catapult salute", "f18", "carrier_launch"),
        ("lock enemy with jhmcs or amraam", "f-18", "radar_lock"),
        ("gunsight attack target", "P-51D", "weapons_attack"),
    ):
        matched = find_workflow_spec(query, ac)
        assert matched is not None
        assert matched.workflow_id == expected

    assert find_workflow_spec("", "F-15C") is None
    assert find_workflow_spec("zzzz_nonexistent_topic", "F-15C") is None


def test_workflow_hydration_slash_mission_and_single_turn_assistant_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_dir = tmp_path / "SavedGamesDCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl/catalog-F-15C.tsv").write_text(
        "1\ts1\tF-15C\n"
        "d1\t(2) Air-to-Air Beyond Visual Range Modes\tModes\t\t2\n"
        "d2\tRadar On/Off\tSensors\t\tI\n"
        "d3\t(3) Close Air Combat Vertical Scan Mode\tModes\t\t3; TX16S: JOY_BTN10\n"
        "d4\tTarget Lock\tSensors\t\tEnter\n"
        "d5\tWeapon Fire\tWeapons\t\tTX16S: JOY_BTN7\n",
        encoding="utf-8",
    )

    # Offline workflow listing and hydrated lookup.
    listed = dcs_tools.list_workflows(dcs_dir, "F-15C")
    assert listed["aircraft"] == "F-15C"
    assert listed["total"] == 9

    hydrated = dcs_tools.get_workflow(dcs_dir, "lock on an enemy", "F-15C")
    assert hydrated["workflow_id"] == "radar_lock"
    assert hydrated["session"] == "offline"
    assert any(c["label"] == "Radar On/Off" and "I" in c["bindings"] for c in hydrated["commands"])

    with pytest.raises(InvalidInputError, match="required"):
        dcs_tools.get_workflow(dcs_dir, "   ", "F-15C")
    with pytest.raises(InvalidInputError, match="No workflow"):
        dcs_tools.get_workflow(dcs_dir, "submarine_torpedo_xyz", "F-15C")

    # Offline /workflows and /workflow slash commands.
    store = ChatStore(tmp_path / "chat")
    store.save_settings(ChatSettings(dcs_dir=str(dcs_dir), cockpit_commands=True))
    cid = store.new_chat()
    wf_list_text = slash_commands.reply(store, cid, "/workflows F-15C", threading.Event())
    assert wf_list_text is not None
    assert "radar_lock" in wf_list_text
    wf_detail_text = slash_commands.reply(
        store, cid, "/workflow F-15C lock on an enemy", threading.Event()
    )
    assert wf_detail_text is not None
    assert "Radar On/Off: I" in wf_detail_text
    assert "Verify:" in wf_detail_text

    # Live cockpit: get_workflow pre-discovers executable command IDs in 1 hop for LFM/OpenRouter,
    # and mission_tools exposes get_workflow as well.
    (dcs_dir / "dcsctl/status.txt").write_text(
        "protocol=1\nphase=simulation\naircraft=F-15C\nsession=live_wf\npaused=false\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "dcsctl.adapters.native_commands.catalogue",
        lambda *_a: catalog_tools.cached_bindings(dcs_dir, "F-15C"),
    )
    assert "/workflow" in command_completion.suggest(store, cid, "/wo")

    mt = mission_tools.MissionTools(store)
    assert mt.call("get_workflow", {"aircraft": "F-15C"})["total"] == 9
    live_wf = mt.call("get_workflow", {"workflow": "radar_lock", "aircraft": "F-15C"})
    radar_cmd_id = next(c["id"] for c in live_wf["commands"] if c["label"] == "Radar On/Off")

    # Prove local LFM / OpenRouter can call get_workflow on Turn 1 and execute_command on Turn 2
    # WITHOUT burning extra search_commands turns!
    executed_ids: list[str] = []

    def fake_execute(_s: object, cmd_id: str, *_a: object, **_kw: object) -> str:
        executed_ids.append(cmd_id)
        return "Radar On/Off: sent [Keybind: I]"

    monkeypatch.setattr(dcs_tools, "execute", fake_execute)
    turns = iter(
        [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "t1",
                        "type": "function",
                        "function": {
                            "name": "get_workflow",
                            "arguments": json.dumps({"workflow": "radar_lock"}),
                        },
                    }
                ],
            },
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "t2",
                        "type": "function",
                        "function": {
                            "name": "execute_command",
                            "arguments": json.dumps({"command_id": radar_cmd_id, "value": None}),
                        },
                    }
                ],
            },
        ]
    )
    monkeypatch.setattr(sim_assistant, "_complete", lambda *_a: next(turns))
    out = sim_assistant.reply(
        store, cid, "turn radar on for enemy lock", "test-key", threading.Event()
    )
    assert "Radar On/Off: sent" in out
    assert executed_ids == [radar_cmd_id]
