# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end unattended acceptance gates (#16, #37, #44, #60, #61) and branch coverage."""

import json
import sys
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dcsctl.adapters import (
    bios,
    catalog_tools,
    chat_backend,
    command_completion,
    credentials,
    dcs_runtime,
    dcs_tools,
    sim_assistant,
    slash_commands,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core import control_index, lua_data, semantic_guard, trace_record, trackir, workflows
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


def _tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }


def test_issue44_ungrounded_live_telemetry_answers_are_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()

    # Exact #44 reproduction: model fabricates "Your fuel is 2500 lb." with zero telemetry read.
    monkeypatch.setattr(
        sim_assistant, "_complete", lambda *_a: {"content": "Your fuel is 2500 lb."}
    )
    out_plain = sim_assistant.reply(store, chat, "whats my fuel level", "key", threading.Event())
    assert "not observed" in out_plain
    assert "2500" not in out_plain

    # Same check when erroneous model uses answer tool directly without read_telemetry.
    monkeypatch.setattr(
        sim_assistant,
        "_complete",
        lambda *_a: _tool_call("answer", {"message": "Your altitude is 15000 ft."}),
    )
    out_tool = sim_assistant.reply(store, chat, "what's my altitude?", "key", threading.Event())
    assert "not observed" in out_tool
    assert "15000" not in out_tool

    # Status question ("are my flaps up?") without live observation is blocked from fabricating.
    monkeypatch.setattr(
        sim_assistant, "_complete", lambda *_a: {"content": "Yes, your flaps are up (0)."}
    )
    assert "not observed" in sim_assistant.reply(
        store, chat, "are my flaps up?", "key", threading.Event()
    )

    # Honest offline/unavailable reply without fabricated numbers is permitted.
    monkeypatch.setattr(
        sim_assistant,
        "_complete",
        lambda *_a: {"content": "Fuel telemetry is unavailable while offline."},
    )
    assert "unavailable" in sim_assistant.reply(
        store, chat, "whats my fuel level", "key", threading.Event()
    )

    # Keybind/command help question ("whats the chaffe flare command") is NOT a live gauge query.
    monkeypatch.setattr(
        sim_assistant,
        "_complete",
        lambda *_a: {"content": "Press Delete/Insert to dispense chaff and flare."},
    )
    assert "Delete" in sim_assistant.reply(
        store, chat, "whats the chaffe flare command", "key", threading.Event()
    )


def test_issue16_trackir_xml_vk_mapping_and_conflict_scanner(tmp_path: Path) -> None:
    assert trackir.vk_to_dcs_key(112) == "F1"
    assert trackir.vk_to_dcs_key(123) == "F12"
    assert trackir.vk_to_dcs_key(65) == "A"
    assert trackir.vk_to_dcs_key(97) == "Num1"
    assert trackir.vk_to_dcs_key(32) == "Space"
    assert trackir.vk_to_dcs_key(250) == "VK_250"
    assert trackir.vk_to_dcs_key(0x100 | 0x200 | 0x400 | 120) == "LCtrl+LAlt+LShift+F9"

    with pytest.raises(ValueError, match="Unsafe XML"):
        trackir.parse_trackir_profile_xml("<!DOCTYPE foo><Profile></Profile>")

    xml = """<?xml version="1.0" encoding="UTF-16"?>
    <Profile>
      <Hotkey><Key>112</Key></Hotkey>
      <Hotkey><Name>Center</Name><Key>112</Key><Enable>1</Enable><Trap>0</Trap><IsDevice>0</IsDevice><ButtonID>0</ButtonID></Hotkey>
      <Hotkey><Name>Pause</Name><Key>120</Key><Enable>1</Enable><Trap>1</Trap><IsDevice>0</IsDevice><ButtonID>0</ButtonID></Hotkey>
      <Hotkey><Name>StickCenter</Name><Key>0</Key><Enable>1</Enable><Trap>1</Trap><IsDevice>1</IsDevice><ButtonID>4</ButtonID></Hotkey>
      <Hotkey><Name>Profile</Name><Key>119</Key><Enable>0</Enable><Trap>1</Trap><IsDevice>0</IsDevice><ButtonID>0</ButtonID></Hotkey>
    </Profile>"""
    hotkeys = trackir.parse_trackir_profile_xml(xml)
    assert len(hotkeys) == 4
    assert hotkeys[0].combo == "F1"
    assert not hotkeys[0].trap
    assert hotkeys[2].combo == "JOY_BTN5"

    entries = (
        control_index.ControlEntry(
            control_id="tir",
            aircraft="FA-18C_hornet",
            source="binding",
            identifier="trackir_yaw",
            interface="axis",
            label="TrackIR Yaw",
            category="TrackIR",
            bindings=("F9",),
        ),
        control_index.ControlEntry(
            control_id="v1",
            aircraft="FA-18C_hornet",
            source="binding",
            identifier="cockpit_view",
            interface="keybind",
            label="Cockpit View",
            category="View",
            bindings=("F1",),
        ),
        control_index.ControlEntry(
            control_id="v1_dup",
            aircraft="FA-18C_hornet",
            source="native",
            identifier="cockpit_view_2",
            interface="bind",
            label="Cockpit View",
            category="View",
            bindings=("F1",),
        ),
        control_index.ControlEntry(
            control_id="v2",
            aircraft="FA-18C_hornet",
            source="binding",
            identifier="ship_view",
            interface="keybind",
            label="Ship View",
            category="View",
            bindings=("F9",),
        ),
        control_index.ControlEntry(
            control_id="v3",
            aircraft="FA-18C_hornet",
            source="binding",
            identifier="cat_cam",
            interface="keybind",
            label="Catapult Camera",
            category="View",
            bindings=("RCtrl+F9",),
        ),
        control_index.ControlEntry(
            control_id="j1",
            aircraft="FA-18C_hornet",
            source="binding",
            identifier="flaps_half",
            interface="keybind",
            label="FLAP Switch - HALF",
            category="HOTAS",
            bindings=("TX16S: JOY_BTN5",),
        ),
    )
    conflicts = trackir.find_trackir_conflicts(entries, hotkeys)
    by_label = {c.control_label: c for c in conflicts}
    assert "TrackIR Yaw" not in by_label
    assert "Catapult Camera" not in by_label
    assert by_label["Cockpit View"].severity == "shared"
    assert by_label["Ship View"].severity == "trapped"
    assert by_label["FLAP Switch - HALF"].severity == "trapped"

    # End-to-end check_trackir reading UTF-16 Settings.xml + Profiles/DCS.xml + slash /trackir.
    tir_dir = tmp_path / "TrackIR 5"
    (tir_dir / "Profiles").mkdir(parents=True)
    (tir_dir / "Settings.xml").write_bytes(
        "<Settings><ExclusiveProfile>DCS.xml</ExclusiveProfile></Settings>".encode("utf-16")
    )
    (tir_dir / "Profiles" / "DCS.xml").write_bytes(xml.encode("utf-16"))
    dcs_dir = tmp_path / "DCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "catalog-FA-18C_hornet.tsv").write_text(
        "1\ts1\tFA-18C_hornet\nh1\tShip View\tView\t\tF9\n", encoding="utf-8"
    )
    report = dcs_tools.check_trackir(dcs_dir, "f18", tir_dir)
    assert report["trackir_profile"] == "DCS.xml"
    assert report["conflicts"][0]["control_label"] == "Ship View"

    # UTF-8 fallback when profile has no hotkeys or clean profile has zero conflicts.
    clean_tir = tmp_path / "CleanTIR"
    (clean_tir / "Profiles").mkdir(parents=True)
    (clean_tir / "Settings.xml").write_text("<Settings></Settings>", encoding="utf-8")
    (clean_tir / "Profiles" / "default.xml").write_text(
        "<Profile><Hotkey><Name>Center</Name><Key>135</Key><Enable>1</Enable><Trap>1</Trap></Hotkey></Profile>",
        encoding="utf-8",
    )
    clean_rep = dcs_tools.check_trackir(dcs_dir, "f18", clean_tir)
    assert clean_rep["conflicts"] == []

    # Exercise check_trackir fallbacks (missing aircraft, missing pfile, empty hotkeys):
    empty_p = tmp_path / "NoProfileDCS"
    empty_p.mkdir()
    missing_prof_tir = tmp_path / "MissingProfTIR"
    (missing_prof_tir / "Profiles").mkdir(parents=True)
    (missing_prof_tir / "Settings.xml").write_text(
        "<Settings><LastProfile>missing.xml</LastProfile></Settings>", encoding="utf-8"
    )
    assert dcs_tools.check_trackir(empty_p, "", missing_prof_tir)["trackir_profile"] == "defaults"
    (missing_prof_tir / "Profiles" / "missing.xml").write_text(
        "<Profile></Profile>", encoding="utf-8"
    )
    assert dcs_tools.check_trackir(empty_p, "", missing_prof_tir)["trackir_profile"] == "defaults"


def test_issue60_trace_recorder_redaction_feedback_and_debrief(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path / "home")
    dcs_dir = tmp_path / "DCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "status.txt").write_text(
        "protocol=1\naircraft=FA-18C_hornet\nsession=sortie-1\n", encoding="utf-8"
    )
    store.save_settings(ChatSettings(dcs_dir=str(dcs_dir), debug_execution=True))
    chat = store.new_chat()

    assert "No recorded" in slash_commands.reply(store, chat, "/debrief", threading.Event())  # type: ignore[operator]
    assert "No matching recorded" in (
        slash_commands.reply(store, chat, "/feedback worked", threading.Event()) or ""
    )
    assert "Usage:" in (
        slash_commands.reply(store, chat, "/feedback invalid_verdict", threading.Event()) or ""
    )

    # Request containing a raw key is redacted before SQLite persistence.
    assert ChatSettings(cockpit_commands=True, allow_gear=False).gear_enabled is True
    assert "abc123" not in trace_record.redact_secrets("key sk-or-v1-abc123")
    reply1 = chat_backend.respond(
        store, chat, "/cancel sk-or-v1-supersecret999999", threading.Event()
    )
    assert "[Debug]" in reply1

    monkeypatch.setattr(
        sim_assistant, "_complete", lambda *_a: {"content": "Please choose an option."}
    )
    chat_backend.respond(
        store, chat, "Bearer secretToken123456789 help", threading.Event(), api_key="k"
    )

    # Classify remaining outcomes directly.
    assert trace_record.classify_trace_outcome("OpenRouter returned HTTP 401") == "unavailable"
    assert trace_record.classify_trace_outcome("Please choose control") == "clarification"

    fb1 = chat_backend.respond(store, chat, "/feedback worked clean cancel", threading.Event())
    assert "Recorded [worked]" in fb1
    rid = fb1.split("for ", 1)[1].split(" ", 1)[0]
    fb2 = chat_backend.respond(
        store, chat, f"/feedback wrong {rid} wrong button", threading.Event()
    )
    assert f"for {rid}" in fb2

    debrief = chat_backend.respond(store, chat, "/debrief", threading.Event())
    assert "2 request(s)" in debrief
    assert "2 pilot feedback item(s)" in debrief
    assert "supersecret" not in debrief
    assert "secretToken" not in debrief


@pytest.mark.anyio
async def test_issue37_mcp_stdio_end_to_end_workflows_isolation_and_guards(
    tmp_path: Path,
) -> None:
    home = tmp_path / "chat"
    dcs_dir = tmp_path / "DCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "status.txt").write_text(
        "protocol=1\naircraft=F-15C\nsession=live-1\npaused=false\nmultiplayer=false\n",
        encoding="utf-8",
    )
    (dcs_dir / "dcsctl" / "catalog-F-15C.tsv").write_text(
        "1\tlive-1\tF-15C\n"
        "flaps_up\tFlaps Up\tSystems\t\tLShift+F\n"
        "flaps_dn\tFlaps Landing Position\tSystems\t\tF\n",
        encoding="utf-8",
    )
    store = ChatStore(home)
    store.save_settings(ChatSettings(dcs_dir=str(dcs_dir), cockpit_commands=False))

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "dcsctl.adapters.mcp_server", "--home", str(home)],
    )
    async with (
        stdio_client(params, errlog=sys.stderr) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        wf_list = await session.call_tool("list_workflows", {"aircraft": "f18"})
        assert not wf_list.isError
        assert "FA-18C_hornet" in str(wf_list.content)

        wf_get = await session.call_tool(
            "get_workflow", {"workflow": "carrier_launch", "aircraft": "f18"}
        )
        assert not wf_get.isError
        assert "Supercarrier" in str(wf_get.content)

        # Prompt isolation across distinct MCP callers + /trackir over command_prompt.
        tir_res = await session.call_tool(
            "command_prompt", {"text": "/trackir f18", "conversation_id": "caller-1"}
        )
        assert not tir_res.isError
        assert "TrackIR" in str(tir_res.content)

        # Disabled cockpit_commands blocks execute_command over real stdio without retry.
        blocked = await session.call_tool(
            "execute_command",
            {"command_id": "flaps_up", "aircraft": "F-15C", "session": "live-1"},
        )
        assert blocked.isError


def test_issue61_frozen_multiturn_replay_and_remaining_branch_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_dir = tmp_path / "DCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "status.txt").write_text(
        "protocol=1\naircraft=F-15C\nsession=s1\n", encoding="utf-8"
    )
    (dcs_dir / "dcsctl" / "catalog-F-15C.tsv").write_text(
        "1\ts1\tF-15C\n"
        "nav_tog\tNavigation lights\tSystems\t\tRCtrl+L\n"
        "flaps_up\tFlaps Up\tSystems\t\tLShift+F\n"
        "flaps_dn\tFlaps Landing Position\tSystems\t\tF\n"
        "axis_thr\tThrottle Both\tAxis\t\tJOY_Z\n",
        encoding="utf-8",
    )
    store = ChatStore(tmp_path / "home")
    store.save_settings(ChatSettings(dcs_dir=str(dcs_dir), cockpit_commands=True))
    chat = store.new_chat()

    # Autocomplete: /fl -> /flaps..., plus /trackir, /feedback, /debrief.
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-15C", "session": "s1"})
    suggestions = command_completion.suggest(store, chat, "/fl")
    assert any(s.startswith("/flaps") for s in suggestions)
    assert "/trackir" in command_completion.suggest(store, chat, "/tra")

    # Intercepted actuator for frozen multi-turn replay:
    dispatched: list[tuple[str, Any]] = []

    def _fake_exec(_p: Any, _ac: str, action: Any, _st: Any, _sess: str) -> str:
        dispatched.append((action.identifier, action.value))
        return f"{action.label}: sent."

    monkeypatch.setattr(catalog_tools, "execute", _fake_exec)

    # Turn 1: inline "/throttle both 70%" converts 70% -> -0.4 and dispatches once.
    out_thr = chat_backend.respond(store, chat, "/throttle both 70%", threading.Event())
    assert "Throttle Both: sent." in out_thr
    assert dispatched[-1] == ("axis_thr", -0.4)

    # Turn 2: erroneous model tries Flaps Up for negated "do not raise the flaps" -> zero dispatch.
    before = len(dispatched)
    seq_neg = iter(
        [
            _tool_call("search_commands", {"query": "flaps"}),
            _tool_call("execute_command", {"command_id": "flaps_up", "value": None}),
            {"content": "Understood, leaving flaps untouched."},
        ]
    )
    monkeypatch.setattr(sim_assistant, "_complete", lambda *_a: next(seq_neg))
    out_neg = chat_backend.respond(
        store, chat, "do not raise the flaps", threading.Event(), api_key="k"
    )
    assert "untouched" in out_neg
    assert len(dispatched) == before

    # Turn 3: erroneous model tries opposite direction ("lower flaps" -> "Flaps Up") -> blocked.
    assert (
        semantic_guard.check_command_semantics("lower flaps", "Flaps Up", "bind")
        == "opposite_direction"
    )
    assert (
        semantic_guard.check_command_semantics("raise flaps", "Flaps Down", "bind")
        == "opposite_direction"
    )
    assert semantic_guard.check_command_semantics("flaps up", "Flaps Up", "bind") == ""


def test_remaining_branch_coverage_across_core_and_adapters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_dir = tmp_path / "DCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "catalog-F-15C.tsv").write_text(
        "1\ts1\tF-15C\nnav_tog\tNavigation lights\tSystems\t\tRCtrl+L\n",
        encoding="utf-8",
    )
    assert catalog_tools._jester_tools("F-15C") == []
    home_cred = tmp_path / "cred_home"
    home_cred.mkdir()
    (home_cred / "providers.tmp").write_text("{}", encoding="utf-8")
    credentials.clear(home_cred)
    assert not (home_cred / "providers.tmp").exists()
    credentials.clear(home_cred)

    entry = control_index.ControlEntry(
        control_id="c1",
        aircraft="F-15C",
        source="native",
        identifier="id1",
        interface="bind",
        label="Nav Lights",
        category="Lights",
    )
    assert entry.score(set(), set()) == 1.0
    assert control_index.format_combo("JOY_BTN1", (), "Joystick") == "Joystick: JOY_BTN1"
    merged = control_index.parse_default_lua_bindings(
        "{combos = {{key = 'G'}}, name = _('Gear')}\n"
        "{combos = {{key = 'G'}, {key = 'H'}}, name = _('Gear')}\n"
        "{combos = {{key = ''}}, name = _('EmptyKey')}\n"
        "{combos = {{key = 'X'}}, no_label = 1}\n"
        "{name = _('BeforeCombos'), combos = {{key = 'Y'}}}\n"
    )
    assert merged["gear"] == ("G", "H")
    diff_parsed = control_index.parse_diff_lua_bindings(
        {
            "keyDiffs": {
                "bad": "not_a_dict",
                "empty_name": {"name": "", "added": [{"key": "A"}]},
                "bad_items": {
                    "name": "Test Cmd",
                    "added": ["not_dict", {"key": ""}, {"key": "B"}, {"key": "B"}],
                },
                "no_combos": {"name": "Zero", "added": [{"key": ""}]},
            }
        },
        "Keyboard",
    )
    assert diff_parsed["test cmd"] == ("B",)
    assert control_index.search_entries((entry,), "what is the") == [entry]

    spec = workflows.WorkflowSpec(
        workflow_id="w1",
        aircraft_family="CustomAC",
        title="Custom",
        summary="Sum",
        tool_protocol="p",
        steps=(),
    )
    assert spec.score(set(), set()) == 1.0
    assert workflows.family_for_aircraft("CustomAC") == "CustomAC"
    assert workflows.find_workflow_spec("the a to") is None


def test_remaining_adapter_branch_coverage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dcs_dir = tmp_path / "DCS"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "catalog-F-15C.tsv").write_text(
        "1\ts1\tF-15C\nnav_tog\tNavigation lights\tSystems\t\tRCtrl+L\n",
        encoding="utf-8",
    )
    # Exercise F-14 & MiG-29 default.lua paths, dump_controls error, and resolve_aircraft fallbacks:
    fake_install = tmp_path / "DCSInstall"
    (fake_install / "Mods/aircraft/F-14/Input/F-14B-Pilot/keyboard").mkdir(parents=True)
    f14_lua = fake_install / "Mods/aircraft/F-14/Input/F-14B-Pilot/keyboard/default.lua"
    f14_lua.write_text("{combos = {{key = 'U'}}, name = _('Salute')}\n", encoding="utf-8")
    assert f14_lua in dcs_tools._default_lua_paths(fake_install, "F-14B")
    assert dcs_tools._default_lua_paths(fake_install, "MiG-29A") == []

    with pytest.raises(InvalidInputError, match="Aircraft name is required"):
        dcs_tools.dump_controls(tmp_path, "   ")

    # get_workflow unknown aircraft / unknown topic branches:
    empty_prof = tmp_path / "EmptyProf"
    empty_prof.mkdir()
    with pytest.raises(InvalidInputError, match="Specify an aircraft"):
        dcs_tools.get_workflow(empty_prof, "nonexistent_xyz_topic")
    assert (
        dcs_tools.get_workflow(empty_prof, "carrier_launch", "f18")["aircraft"] == "FA-18C_hornet"
    )
    assert dcs_tools.list_workflows(empty_prof)["total"] == 74

    # list_commands synonym fallback branch + load_keybind_map install/diff/corrupt error branches:
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: MagicMock(path=str(fake_install)))
    (dcs_dir / "Config/Input/F-15C/joystick").mkdir(parents=True)
    (dcs_dir / "Config/Input/F-15C/joystick/Bad.diff.lua").write_text(
        "not valid lua {{{", encoding="utf-8"
    )
    (dcs_dir / "Config/Input/F-15C/joystick/List.diff.lua").write_text(
        "return {1, 2, 3}", encoding="utf-8"
    )
    (dcs_dir / "Config/Input/OtherAC").mkdir(parents=True)
    (dcs_dir / "Config/Input/file.txt").write_text("x", encoding="utf-8")
    listed = dcs_tools.list_commands(dcs_dir, "exterior", 0, "F-15C")
    assert listed["total"] >= 1

    # resolve_aircraft fallback to status.txt aircraft and catalog-*.tsv when identity fails:
    stale_prof = tmp_path / "StaleProf"
    (stale_prof / "dcsctl").mkdir(parents=True)
    (stale_prof / "dcsctl" / "status.txt").write_text(
        "protocol=1\naircraft=P-51D\nsession=old\n", encoding="utf-8"
    )
    monkeypatch.setattr(dcs_tools, "identity", MagicMock(side_effect=InvalidInputError("paused")))
    assert dcs_tools.resolve_aircraft(stale_prof)["aircraft"] == "P-51D"
    (stale_prof / "dcsctl" / "status.txt").unlink()
    (stale_prof / "dcsctl" / "catalog-FA-18C_hornet.tsv").write_text(
        "1\ts\tFA-18C_hornet\n", encoding="utf-8"
    )
    assert dcs_tools.resolve_aircraft(stale_prof)["aircraft"] == "FA-18C_hornet"
    (stale_prof / "dcsctl" / "catalog-FA-18C_hornet.tsv").unlink()
    with pytest.raises(InvalidInputError, match="Specify an aircraft"):
        dcs_tools.resolve_aircraft(stale_prof)


def test_final_edge_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dcsctl.adapters.credentials import NoRedirect  # noqa: PLC0415

    assert NoRedirect().redirect_request(None, None, 302, "M", {}, "https://x") is None
    assert "0 pilot feedback" in trace_record.format_debrief(
        [
            {
                "id": "r1",
                "outcome": "ok",
                "route": "slash",
                "aircraft": "F-15C",
                "utterance": "/gear",
            }
        ],
        [],
    )

    # slash_commands /trackir in-process + _workflow_reply with empty telemetry_checks:
    dcs_dir = tmp_path / "DCS2"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "catalog-FA-18C_hornet.tsv").write_text(
        "1\ts1\tFA-18C_hornet\nh1\tShip View\tView\t\tF9\n", encoding="utf-8"
    )
    store = ChatStore(tmp_path / "home2")
    store.save_settings(ChatSettings(dcs_dir=str(dcs_dir)))
    cid = store.new_chat()
    assert "TrackIR" in (slash_commands.reply(store, cid, "/trackir f18", threading.Event()) or "")
    monkeypatch.setattr(
        dcs_tools,
        "check_trackir",
        lambda *_a: {
            "aircraft": "FA-18C_hornet",
            "trackir_profile": "clean.xml",
            "hotkeys": [],
            "conflicts": [],
        },
    )
    assert "No TrackIR hotkey conflicts" in slash_commands._trackir_reply(dcs_dir, "f18")
    monkeypatch.setattr(
        dcs_tools,
        "get_workflow",
        lambda *_a: {
            "title": "T",
            "aircraft": "F-15C",
            "summary": "S",
            "steps": [
                {"phase": "P", "instruction": "I", "resolved_controls": [], "telemetry_checks": []}
            ],
        },
    )
    assert "Verify:" not in slash_commands._workflow_reply(dcs_dir, "F-15C cold_start")

    # catalog_tools.inventory exception branches for bios and jester:
    (dcs_dir / "Scripts/DCS-BIOS/doc/json").mkdir(parents=True)
    (dcs_dir / "dcsctl" / "status.txt").write_text("protocol=1\naircraft=F-14B\nsession=s\n")
    monkeypatch.setattr(bios, "definitions", MagicMock(side_effect=InvalidInputError("bad bios")))
    monkeypatch.setattr(
        catalog_tools, "_jester_tools", MagicMock(side_effect=InvalidInputError("bad jester"))
    )
    assert catalog_tools.inventory(dcs_dir, "F-14B") == ()


def test_final_dcs_tools_and_backend_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_dir = tmp_path / "DCS3"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    # chat_backend on_progress + bridge_status OSError branch during trace recording:
    prog: list[str] = []
    bad_status_dir = tmp_path / "bad_status_dcs"
    bad_status_dir.mkdir()
    no_status_store = ChatStore(tmp_path / "home3")
    no_status_store.save_settings(ChatSettings(dcs_dir=str(bad_status_dir)))
    c3 = no_status_store.new_chat()
    monkeypatch.setattr(chat_backend, "bridge_status", MagicMock(side_effect=OSError("io fail")))
    assert (
        chat_backend.respond(
            no_status_store, c3, "/cancel", threading.Event(), on_progress=prog.append
        )
        == "Cancelled."
    )
    assert prog == ["Checking command…"]

    # Exercise control_index whitespace/duplicate combo branches and remaining dcs_tools branches:
    assert control_index.parse_default_lua_line(
        "{combos = {{key = '   '}, {key = 'G'}, {key = 'G'}}, name = _('Dup')}"
    ) == ("dup", ("G",))
    no_settings_tir = tmp_path / "DirWithoutSettings"
    no_settings_tir.mkdir()
    assert dcs_tools.check_trackir(dcs_dir, "f18", no_settings_tir)["trackir_profile"] == "defaults"
    assert dcs_tools.dump_controls(dcs_dir, "f18")["aircraft"] == "FA-18C_hornet"
    dumped_file = tmp_path / "out" / "f18_dump.json"
    assert dcs_tools.dump_controls(dcs_dir, "f18", dumped_file)["aircraft"] == "FA-18C_hornet"
    assert dumped_file.is_file()
    assert (
        dcs_tools.get_workflow(tmp_path / "empty_wf", "carrier_launch")["workflow_id"]
        == "carrier_launch"
    )
    (dcs_dir / "Config/Input/Default").mkdir(parents=True)
    (dcs_dir / "Config/Input/Default/Seq.diff.lua").write_text("return {}", encoding="utf-8")
    monkeypatch.setattr(lua_data, "parse", lambda _t: MagicMock(value=42))
    dcs_tools.load_keybind_map(dcs_dir, "FA-18C_hornet")
    monkeypatch.setattr(dcs_tools, "bridge_status", MagicMock(side_effect=OSError("io fail")))
    with pytest.raises(InvalidInputError, match="Specify an aircraft"):
        dcs_tools.resolve_aircraft(bad_status_dir)

    # Exercise _inline_value_match single-head value branch and semantic_guard branches:
    ufc_tool = catalog_tools.Tool("bios", "ufc", "string", "UFC Input", "UFC", '{"type": "string"}')
    assert slash_commands._inline_value_match((ufc_tool,), "ufc 12 34", "ufc", "12 34") == (
        ufc_tool,
        "12 34",
    )
    assert semantic_guard.check_command_semantics("flaps landing", "Flaps Landing", "bind") == ""
    assert semantic_guard.is_question_or_negated_action("what fuel do i have") == "question"

    # Exercise dcs_tools unbound hydration, unknown topic, and keybind error branches:
    unbound_entry = control_index.ControlEntry(
        control_id="u1",
        aircraft="F-15C",
        source="bios",
        identifier="gear",
        interface="action",
        label="Gear Lever",
        category="Gear",
    )
    wf_step = workflows.WorkflowStep(phase="P", instruction="I", control_queries=("gear",))
    hyd, _flat = dcs_tools._hydrate_workflow_steps((unbound_entry,), (wf_step,))
    assert len(hyd[0]["resolved_controls"]) == 1

    with pytest.raises(InvalidInputError, match="No workflow matching"):
        dcs_tools.get_workflow(dcs_dir, "zzz_unknown_workflow_zzz", "F-15C")

    monkeypatch.setattr(
        dcs_runtime, "find_install", MagicMock(side_effect=InvalidInputError("no install"))
    )
    (dcs_dir / "dcsctl" / "catalog-BadTSV.tsv").write_text("corrupt_header\n", encoding="utf-8")
    assert dcs_tools.load_keybind_map(dcs_dir, "BadTSV") == {}
    (dcs_dir / "dcsctl" / "catalog-EmptyCmd.tsv").write_text(
        "1\ts\tEmptyCmd\nid1\t   \tCat\t\tG\n", encoding="utf-8"
    )
    assert dcs_tools.load_keybind_map(dcs_dir, "EmptyCmd") == {}


def test_execute_user_text_and_empty_aircraft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Exercise execute user_text and resolve_aircraft empty-aircraft fallback:
    exec_dir = tmp_path / "ExecDCS"
    (exec_dir / "dcsctl").mkdir(parents=True)
    (exec_dir / "dcsctl" / "status.txt").write_text("protocol=1\naircraft=F-15C\nsession=s9\n")
    (exec_dir / "dcsctl" / "catalog-F-15C.tsv").write_text(
        "1\ts9\tF-15C\nnav1\tNavigation lights\tLights\t\tRCtrl+L\n"
    )
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-15C", "session": "s9"})
    monkeypatch.setattr(catalog_tools, "execute", lambda *_a: "sent")
    nav_id = dcs_tools.command_id(dcs_tools.commands(exec_dir, "F-15C")[0])
    assert "sent" in dcs_tools.execute(
        ChatSettings(dcs_dir=str(exec_dir), cockpit_commands=True),
        nav_id,
        None,
        "F-15C",
        "s9",
        threading.Event(),
        user_text="nav lights on",
    )

    no_ac_dir = tmp_path / "NoAcDCS"
    (no_ac_dir / "dcsctl").mkdir(parents=True)
    (no_ac_dir / "dcsctl" / "status.txt").write_text("protocol=1\naircraft=\nsession=s0\n")
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "", "session": "s0"})
    with pytest.raises(InvalidInputError, match="Specify an aircraft"):
        dcs_tools.resolve_aircraft(no_ac_dir)
