# SPDX-License-Identifier: GPL-3.0-or-later
"""Exhaustive Chuck's Guide & installed-manual subsystem verification across all 27 profiles."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import zipfile
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import dcsctl
from dcsctl.adapters import (
    auto_cms,
    bios_mirror,
    coach,
    cockpit_ops,
    command_completion,
    dcs_runtime,
    dcs_tools,
    highlight,
    launcher,
    mcp_server,
    native_commands,
    sim_assistant,
    sim_registry,
    slash_commands,
)
from dcsctl.adapters import flight_engineer as fe_adapter
from dcsctl.adapters import tts as tts_adapter
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core import (
    aircraft_modules,
    clickable,
    control_index,
    crew_ai,
    flight_engineer,
    hud_banner,
    lua_data,
    mission_corpus,
    routing_gate,
    scenario_builder,
    semantic_guard,
    tactical,
    trace_record,
    voice,
    workflows,
)
from dcsctl.core import tts as tts_core
from dcsctl.core.assists import FlightContext, SimId, ThreatState
from dcsctl.core.chat import ChatSettings
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError, IoError
from dcsctl.core.scenario_builder import ScenarioSpec
from dcsctl.sims import bms as bms_mod
from dcsctl.sims.bms import BmsSimPlugin
from dcsctl.sims.nuclear_option import (
    DEFAULT_BINDINGS,
    NuclearOptionPlugin,
    plan_nuclear_option_cms,
)


def test_chucks_180_case_subsystem_matrix_flow_and_filters() -> None:
    cases = mission_corpus.build_chucks_subsystem_matrix()
    summary = mission_corpus.summarize_chucks_subsystem_matrix(cases)
    assert summary == dcsctl.chucks_matrix_flow()
    assert summary["total"] == 180
    assert summary["profiles"] == 27
    assert summary["subsystems"] == 18
    assert summary["by_sim"] == {"dcs": 158, "bms": 13, "nuclear_option": 9}
    assert len({c.case_id for c in cases}) == 180

    # Every single SUPPORTED DCS aircraft appears in the exhaustive matrix.
    dcs_acs = {c.aircraft for c in mission_corpus.build_chucks_subsystem_matrix("dcs")}
    assert dcs_acs >= aircraft_modules.SUPPORTED
    assert dcs_acs >= {"UH-60L", "MB-339A"}
    assert len(mission_corpus.build_chucks_subsystem_matrix("dcs", "f-14b")) >= 35
    assert len(mission_corpus.build_chucks_subsystem_matrix("bms")) == 13
    assert len(mission_corpus.build_chucks_subsystem_matrix("nuclear_option")) == 9
    with pytest.raises(ValueError, match="Unknown simulator filter"):
        mission_corpus.build_chucks_subsystem_matrix("xplane")

    # Verify every deterministic core case across all 180 rows.
    for c in cases:
        if c.expect_kind == "jester":
            cid, _val, _lbl = crew_ai.resolve_jester_action(c.aircraft, c.voice_prompt)
            assert any(tok in cid for tok in c.expect_tokens), (c.case_id, cid)
        elif c.expect_kind == "workflow":
            wf = workflows.find_workflow_spec(c.voice_prompt, c.aircraft)
            assert wf is not None, c.case_id
            assert wf.workflow_id in c.expect_tokens, (c.case_id, wf.workflow_id)
        elif c.expect_kind == "power":
            mode = flight_engineer.normalize_power_mode(c.voice_prompt)
            assert mode in c.expect_tokens, (c.case_id, mode)
        elif c.expect_kind == "repeat_refuse":
            status, _msg = semantic_guard.evaluate_repeat_guard(c.voice_prompt, "")
            assert status == "repeat_required", (c.case_id, status)
        elif c.expect_kind == "block_non_radar":
            reason = semantic_guard.is_mechanical_lock_mismatch(
                c.voice_prompt, "Target Lock", c.aircraft
            )
            assert reason in c.expect_tokens, (c.case_id, reason)


def test_f14_lantirn_jester_floats_clickable_f14bu_and_lua_pdcp_dfcs() -> None:
    # Verified Heatblur DCS 2.9 floats: WCS (0.0=auto..0.3=on) and TID range (0.0=auto..0.5=400).
    assert crew_ai.resolve_jester_action("F-14B", "wcs_auto")[:2] == ("10020", 0.0)
    assert crew_ai.resolve_jester_action("F-14B", "wcs_off")[:2] == ("10020", 0.1)
    assert crew_ai.resolve_jester_action("F-14B", "wcs_standby")[:2] == ("10020", 0.2)
    assert crew_ai.resolve_jester_action("F-14B", "wcs_on")[:2] == ("10020", 0.3)
    assert crew_ai.resolve_jester_action("F-14B", "tid_25")[:2] == ("10022", 0.1)
    assert crew_ai.resolve_jester_action("F-14B", "tid_50")[:2] == ("10022", 0.2)
    assert crew_ai.resolve_jester_action("F-14B", "tid_100")[:2] == ("10022", 0.3)
    assert crew_ai.resolve_jester_action("F-14B", "tid_200")[:2] == ("10022", 0.4)
    assert crew_ai.resolve_jester_action("F-14B", "tid_400")[:2] == ("10022", 0.5)
    assert crew_ai.resolve_jester_action("F-14B", "lantirn_designate")[:2] == ("10014", 1.0)
    assert crew_ai.resolve_jester_action("F-14B", "lantirn_narrow")[:2] == ("10035", 0.66)
    assert crew_ai.resolve_jester_action("F-14B", "wpn_gbu12")[:2] == ("10027", 0.27)
    assert crew_ai.resolve_jester_action("F-14BU", "bu_jdam_next")[:2] == ("10039", 0.0)
    assert crew_ai.resolve_jester_action("F-14BU", "bu_lts_on")[:2] == ("10040", 1.0)

    # F-14BU clickabledata folder maps to F14 (restores 3D highlight).
    assert clickable.CLICKABLE_MOD_DIRS["F-14BU"] == "F14"

    # dcsctl-hook.lua unlocks F-14 PDCP (HUD/VDI/HSD) and F-14BU DFCS Control Panel.
    runtime = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    runtime.execute(r"""
      files = {}; now = 10; multiplayer = false; paused = false; device_calls = {}
      os.time = function() return 1234 end
      os.remove = function(p) files[p] = nil; return true end
      os.rename = function(a, b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {writedir = function() return 'test/' end, mkdir = function() end}
      io.open = function(p, m)
        if m == 'r' and not files[p] then return nil end
        if m == 'w' then files[p] = '' end
        return {
          read = function(self, n) return files[p]:sub(1, n) end,
          write = function(self, ...)
            for _, v in ipairs({...}) do files[p] = files[p] .. tostring(v) end
          end,
          close = function() end
        }
      end
      Sim = {
        getRealTime = function() return now end,
        getModelTime = function() return now end,
        getPause = function() return paused end,
        setPause = function(v) paused = v end,
        isMultiplayer = function() return multiplayer end,
        exitProcess = function() end,
        makeScreenShot = function() end,
        getMissionName = function() return 'LANTIRN Test' end,
        setUserCallbacks = function(v) callbacks = v end
      }
      Export = {
        LoIsOwnshipExportAllowed = function() return true end,
        LoGetSelfData = function() return {Name = test_ac} end,
        LoSetCommand = function() end,
        GetDevice = function(id)
          return {
            SetCommand = function(self, cmd, val)
              table.insert(device_calls, {id, cmd, val})
            end
          }
        end
      }
      package.loaded['Input.Data'] = {
        getProfileNameByUnitName = function(n) return n end,
        getProfileKeyCommands = function() return {binding} end,
        getProfileAxisCommands = function() return {} end
      }
      function request(text)
        files['test/dcsctl\\request.txt'] = text
        now = now + 1
        callbacks.onSimulationFrame()
        return files['test/dcsctl\\status.txt']
      end
    """)
    runtime.execute(
        (Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua").read_text(
            encoding="utf-8"
        )
    )
    for idx, (ac, cat, name) in enumerate(
        (
            ("F-14B", "PDCP", "Display mode air to ground"),
            ("F-14BU", "DFCS Control Panel", "Autopilot Altitude Hold"),
        )
    ):
        sess = f"1234-10000-{idx}"
        runtime.globals().test_ac = ac
        runtime.execute(
            f"binding = {{hash='dev1', name='{name}', category='{cat}', "
            "down=3100, cockpit_device_id=40, value_down=1.0}; callbacks.onSimulationStart()"
        )
        assert "ready" in runtime.globals().request(f"1 {sess} 1 10 catalog {ac}\n")
        assert "bind dev1 sent" in runtime.globals().request(f"1 {sess} 2 11 bind dev1\n")
        runtime.globals().callbacks.onMissionLoadBegin()


def test_tgp_lgb_strike_loadouts_and_verified_dcs29_clsids(tmp_path: Path) -> None:
    # All 7 TGP/LGB-capable jets compile valid Lua & .miz with verified DCS 2.9 CLSIDs.
    f16_tgp = "{A111396E-D3E8-4b9c-8AC9-2432489304D5}"
    f16_gbu12 = "{DB769D48-67D7-42ED-A2BE-108D566C8B1E}"
    su25t_vikhr = "{F789E86A-EE2E-4E6B-B81E-D5E5F903B6ED}"
    su25t_merc = "{B1EF6B0E-3D91-4047-A7A5-A99E7D8B4A8B}"
    su25_kh25 = "{79D73885-0801-45a9-917F-C90FE1CE3DFC}"
    cases = (
        ("F-14B", ("{F14-LANTIRN-TP}", "{BRU-32 GBU-12}")),
        ("F-14A-135-GR", ("{F14-LANTIRN-TP}", "{BRU-32 GBU-12}")),
        ("F-14BU", ("{F14-LANTIRN-TP}", "{BRU-32 GBU-38}")),
        ("F-16C_50", (f16_tgp, f16_gbu12)),
        ("FA-18C_hornet", ("{AN_ASQ_228}", "{BRU33_2X_GBU-12}")),
        ("Su-25T", (su25t_vikhr, su25t_merc)),
        ("Su-25", (su25_kh25,)),
    )
    for ac, tokens in cases:
        spec = scenario_builder.generate_random_situation(ac, 11, "tgp_lgb_strike")
        verdict = mission_corpus.evaluate_mission_sanity(spec)
        assert verdict.keep, (ac, verdict)
        miz = scenario_builder.write_scenario_miz(spec, tmp_path, filename=f"{ac}_tgp.miz")
        with zipfile.ZipFile(miz) as zf:
            lua_src = zf.read("mission").decode("utf-8")
        assert isinstance(lua_data.parse(lua_src.replace("mission =", "return", 1)).value, dict)
        for tok in tokens:
            assert tok in lua_src, (ac, tok)
        assert mission_corpus.build_mission_prompts(spec)
        assert len(mission_corpus.build_tiered_probes(spec)) == 3

    # Non-TGP aircraft are rejected cleanly.
    with pytest.raises(InvalidInputError, match="lacks targeting pod"):
        scenario_builder.generate_random_situation("F-15C", 11, "tgp_lgb_strike")
    assert not mission_corpus.evaluate_mission_sanity(
        ScenarioSpec(aircraft="F-15C", situation="tgp_lgb_strike")
    ).keep

    # Verified A-4E-C SEAD Shrike & WVR AIM-9P5 CLSIDs.
    a4_sead = scenario_builder.build_mission_lua(
        scenario_builder.generate_random_situation("A-4E-C", 5, "sead_strike")
    )
    assert "{LAU_34_AGM_45A}" in a4_sead
    a4_wvr = scenario_builder.build_mission_lua(
        scenario_builder.generate_random_situation("A-4E-C", 5, "bfm_fox2")
    )
    assert "{AIM-9P5-ON-ADAPTER}" in a4_wvr


def test_holistic_guards_router_bms_and_ranking_regressions() -> None:
    # 1. Su-25T / A-10A allow A/G Shkval/Maverick target lock while blocking A/A bandit lock.
    assert semantic_guard.is_mechanical_lock_mismatch("target lock", "Target Lock", "Su-25T") == ""
    assert (
        semantic_guard.is_mechanical_lock_mismatch("maverick lock target", "Target Lock", "A-10A")
        == ""
    )
    assert (
        semantic_guard.is_mechanical_lock_mismatch("lock that bandit", "Target Lock", "Su-25T")
        == "non_radar_aircraft_lock_blocked"
    )
    assert (
        semantic_guard.is_mechanical_lock_mismatch(
            "lock him up", "LE FLAPS Switch - LOCK", "F-16C_50"
        )
        == "mechanical_lock_mismatch"
    )

    # 2. F-16 FUEL MASTER Switch - OFF is guarded as engine_cutoff.
    assert semantic_guard._classify_guarded_kind("fuel master off", "FUEL MASTER Switch - OFF") == (
        "engine_cutoff",
        "engine_cutoff",
        "fuel master off",
    )
    assert (
        semantic_guard.evaluate_repeat_guard("fuel master off", "FUEL MASTER Switch - OFF")[0]
        == "repeat_required"
    )
    assert (
        semantic_guard.evaluate_repeat_guard("fuel master on", "FUEL MASTER Switch - MASTER")[0]
        == "none"
    )

    # 3. Hornet 'atc on' (Auto Throttle) does NOT trip radio ATC routing.
    ctx = routing_gate.RouteContext(aircraft="FA-18C_hornet", is_dcs=True, supports_power=True)
    dec_atc = routing_gate.decide_route("atc on", True, True, ctx)
    assert dec_atc.reason != "ops_or_tactical"
    dec_radio = routing_gate.decide_route("call atc inbound", True, True, ctx)
    assert dec_radio.target == "cloud"
    assert dec_radio.reason == "ops_or_tactical"

    # 4. Label > Category + acronym s-symmetry + volume demotion + Air-to-Ground in words().
    tools = [
        SimpleNamespace(label="ECM Power Switch - OPR", category="ECM Pod", interface="bind"),
        SimpleNamespace(label="RIGHT HDPT Switch - ON", category="SNSR PWR", interface="bind"),
        SimpleNamespace(label="Raise helmet visor", category="Sensors", interface="bind"),
        SimpleNamespace(
            label="HMCS SYMBOLOGY INT Knob", category="Left Aux", interface="set_state"
        ),
        SimpleNamespace(label="PILOT Sidewinder Volume", category="Volume", interface="set_state"),
        SimpleNamespace(
            label="Weapon Selector Sidewinder Missiles", category="Stick", interface="bind"
        ),
    ]
    assert dcs_tools.rank_commands(tools[:2], "turn on targeting pod")[0].label == (
        "RIGHT HDPT Switch - ON"
    )
    hmcs_ranked = [t.label for t in dcs_tools.rank_commands(tools[2:4], "jhmcs on")]
    assert "HMCS SYMBOLOGY INT Knob" in hmcs_ranked
    assert dcs_tools.rank_commands(tools[4:6], "fox 2, fox 2")[0].label == (
        "Weapon Selector Sidewinder Missiles"
    )
    assert control_index.expand_query_tokens("drop the tailhook")[0] == {"drop", "hook"}
    assert "ag" in dcs_tools.words("(7) Air-to-Ground Mode")

    # 5. BMS SimEwsJett is blocked; single 'guns' cannot squeeze trigger, 'guns, guns' can.
    assert "simewsjett" in bms_mod._BLOCKED_CALLBACKS
    assert (
        semantic_guard.evaluate_repeat_guard("guns", "STICK: SECOND TRIGGER DETENT")[0]
        == "mismatch"
    )
    assert (
        semantic_guard.evaluate_repeat_guard("guns, guns", "STICK: SECOND TRIGGER DETENT")[0]
        == "satisfied"
    )

    # 6. Live Faster-Whisper cockpit homophones & Viper HDPT tiebreaker.
    assert voice.clean_transcript("Unsto Lantern.") == "unstow lantirn."
    assert voice.clean_transcript("turn on Atflier.") == "turn on atflir."
    assert voice.clean_transcript("SHK Valon.") == "shkval on."
    hdpt_tools = [
        SimpleNamespace(label="LEFT HDPT Switch - ON", category="SNSR PWR", interface="bind"),
        SimpleNamespace(label="RIGHT HDPT Switch - ON", category="SNSR PWR", interface="bind"),
    ]
    assert dcs_tools.rank_commands(hdpt_tools, "turn on targeting pod")[0].label == (
        "RIGHT HDPT Switch - ON"
    )
    assert dcs_tools.rank_commands(hdpt_tools, "turn on hts pod")[0].label == (
        "LEFT HDPT Switch - ON"
    )


def test_local_exec_momentary_error_escalates_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading  # noqa: PLC0415

    store = ChatStore(tmp_path)
    st = store.settings().model_copy(update={"cockpit_commands": True})
    store.save_settings(st)
    disc = {"cid1": ("F-16C_50", "s1", "ICP Master Mode Button, A-G", "set_state")}
    monkeypatch.setattr(
        dcs_tools,
        "execute",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            InvalidInputError("Potential momentary control requires press 1 wrapper.")
        ),
    )
    with pytest.raises(InvalidInputError, match="Potential momentary"):
        sim_assistant._exec_command(
            store,
            st,
            {"command_id": "cid1", "value": 1},
            disc,
            threading.Event(),
            "air to ground mode",
            "c1",
            local=True,
        )
    msg, _res = sim_assistant._exec_command(
        store,
        st,
        {"command_id": "cid1", "value": 1},
        disc,
        threading.Event(),
        "air to ground mode",
        "c1",
        local=False,
    )
    assert msg is not None
    assert "Command not confirmed" in msg

    # Momentary set_state traps, raw jester IDs on Jester calls, and Decrease/Down on 'on' calls
    # are pre-filtered out of _request_context and rejected by check_command_semantics.
    assert (
        semantic_guard.check_command_semantics(
            "lantirn power on", "Decrease RIO LANTIRN Power", "fixed_step"
        )
        == "opposite_direction"
    )
    assert (
        semantic_guard.check_command_semantics("turn on atflir", "FLIR Switch - Down", "bind")
        == "opposite_direction"
    )
    stub_rows = [
        {"id": "b1", "label": "Master Mode Button - A/G", "category": "Panel", "interface": "bind"},
        {
            "id": "s1",
            "label": "Master Mode Button, A/G",
            "category": "Panel",
            "interface": "set_state",
        },
        {"id": "j1", "label": "Jester LANTIRN zoom", "category": "Jester", "interface": "jester"},
    ]
    monkeypatch.setattr(
        sim_assistant,
        "_resolve_live_context",
        lambda *_a, **_k: (
            {"aircraft": "F-14B", "session": "s9", "commands": stub_rows},
            "Flight state: AIRBORNE",
            False,
            tmp_path,
        ),
    )
    disc2: dict[str, tuple[str, str, str, str]] = {}
    sim_assistant._request_context(st, "tell Jester lantirn zoom narrow", disc2)
    assert "s1" not in disc2
    assert "j1" not in disc2
    assert "b1" in disc2


def test_adversarial_round1_safety_and_mcp_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative tests covering Round 1 repeat-guard, cross-control, and MCP sim:* fixes."""
    # C1: Single-utterance cross-synonym repeat-guard bypasses blocked.
    assert semantic_guard.evaluate_repeat_guard("cut throttle to off", "Throttle - OFF")[0] == (
        "repeat_required"
    )
    assert (
        semantic_guard.evaluate_repeat_guard("fire weapon release", "Weapon Release Button")[0]
        == "repeat_required"
    )
    assert (
        semantic_guard.evaluate_repeat_guard(
            "left engine fire, pull fire extinguisher", "Left Engine Fire Ext"
        )[0]
        == "repeat_required"
    )
    # C3: Cross-control misfires blocked + A-4E-C pickle & P-51D bailout verified.
    assert (
        semantic_guard.evaluate_repeat_guard(
            "pickle, pickle", "Weapon Function Selector - BOMBS & GM ARM"
        )[0]
        == "mismatch"
    )
    assert (
        semantic_guard.evaluate_repeat_guard("eject, eject, eject", "Ejection Seat Safety Lever")[0]
        == "mismatch"
    )
    assert semantic_guard.evaluate_repeat_guard("pickle", "Bomb Release Button")[0] == (
        "repeat_required"
    )
    assert semantic_guard.evaluate_repeat_guard("bail out, bail out, bail out", "Bailout")[0] == (
        "satisfied"
    )
    assert semantic_guard.check_action_grounding("lower gear", "", False) == ""

    # C1/C2/C3/C4 QA: Nuclear Option numeric IDs + cross-category bleed + BMS SimPickle + MCP.
    tel_path = tmp_path / "no_tel.json"
    tel_path.write_text(
        '{"aircraft": "FS-20 Vortex", "session": "no-1", "airborne": true, '
        '"paused": false, "multiplayer": false}',
        encoding="utf-8",
    )
    no_plug = NuclearOptionPlugin(
        telemetry_path=tel_path,
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda _b: None,
    )
    bms_root = tmp_path / "bms"
    cfg = bms_root / "User" / "Config"
    cfg.mkdir(parents=True)
    (cfg / "BMS - Full.key").write_text(
        'SimPickle -1 0 0x39 0 0 0 1 "STICK: Pickle"\n'
        'SimTriggerSecondDetent -1 0 0x20 0 0 0 1 "STICK: SECOND TRIGGER DETENT"\n'
        'SimEwsJett -1 0 0x24 2 0 0 1 "CMDS: Jett"\n'
        'SimFuelDump -1 0 0x20 4 0 0 1 "CKPIT: Dump Fuel"\n',
        encoding="utf-8",
    )
    bms_plug = BmsSimPlugin(install_dir=bms_root, sender=lambda _evs: None)
    bms_plug.read_state = lambda: (  # type: ignore[method-assign]
        FlightContext(sim="bms", aircraft="F-16C_50", session="bms-3d", airborne=True),
        ThreatState(),
    )
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda sid: no_plug if sid == "nuclear_option" else (bms_plug if sid == "bms" else None),
    )
    assert sim_registry._resolve_control_label(no_plug, "5") == "Fire"
    assert sim_registry._guard_label("STICK: Pickle", "SimPickle") == "STICK: Pickle (SimPickle)"
    sim_guard_cases: tuple[tuple[str, tuple[SimId, ...], str, bool, str], ...] = (
        (
            "sim:nuclear_option:5",
            ("nuclear_option",),
            "turn on nav lights",
            False,
            "weapon_release_blocked",
        ),
        (
            "sim:nuclear_option:16",
            ("nuclear_option",),
            "turn on nav lights",
            True,
            "destructive_command_blocked",
        ),
        (
            "sim:nuclear_option:50",
            ("nuclear_option",),
            "fox 2, fox 2",
            False,
            "destructive_command_blocked",
        ),
        ("sim:bms:SimPickle", ("bms",), "turn on nav lights", False, "weapon_release_blocked"),
        ("sim:bms:SimFuelDump", ("bms",), "fox 2, fox 2", False, "destructive_command_blocked"),
        ("sim:bms:SimEwsJett", ("bms",), "fox 2, fox 2", False, "destructive_command_blocked"),
        ("sim:nuclear_option:fire", ("nuclear_option",), "", False, "Repeat call required"),
        ("sim:bms:SimPickle", ("bms",), "", False, "Repeat call required"),
    )
    for cmd_id, sims, text, eager, pattern in sim_guard_cases:
        with pytest.raises(InvalidInputError, match=pattern):
            sim_registry.execute_sim_control(cmd_id, sims, user_text=text, allow_destructive=eager)

    st_sim = ChatSettings(dcs_dir="", cockpit_commands=True, enabled_sims=("nuclear_option", "bms"))
    cue_no = mcp_server._check_mcp_repeat_guard(
        st_sim, tmp_path, "sim:nuclear_option:fire", "FS-20 Vortex", "no-1", None, ""
    )
    assert cue_no is not None
    assert "Repeat call required" in cue_no
    cue_bms = mcp_server._check_mcp_repeat_guard(
        st_sim, tmp_path, "sim:bms:SimPickle", "F-16C_50", "bms-3d", None, ""
    )
    assert cue_bms is not None
    assert "Repeat call required" in cue_bms
    assert (
        mcp_server._check_mcp_repeat_guard(
            st_sim, tmp_path, "sim:bms:SimPickle", "F-16C_50", "bms-3d", None, "pickle, pickle"
        )
        is None
    )
    with pytest.raises(InvalidInputError, match="weapon_release_blocked"):
        mcp_server._check_mcp_repeat_guard(
            st_sim, tmp_path, "sim:bms:SimPickle", "F-16C_50", "bms-3d", None, "nav lights"
        )
    assert (
        mcp_server._check_mcp_repeat_guard(st_sim, tmp_path, "sim:bad", "x", "s", None, "") is None
    )
    assert (
        mcp_server._check_mcp_repeat_guard(st_sim, tmp_path, "dcs_id_no_dir", "x", "s", None, "")
        is None
    )
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _sid: None)
    assert (
        mcp_server._check_mcp_repeat_guard(
            st_sim, tmp_path, "sim:bms:SimPickle", "F-16C_50", "bms-3d", None, ""
        )
        is None
    )


def test_adversarial_round1_core_adapters_and_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative tests covering Round 1 core/adapter/mirror edge branches."""
    assert "stow" not in control_index.expand_query_tokens("unstow lantirn")[1]
    assert (
        semantic_guard.check_command_semantics("unstow lantirn", "RIO LANTIRN Stow", "bind")
        == "opposite_direction"
    )
    with pytest.raises(InvalidInputError, match="F-14BU"):
        crew_ai.resolve_jester_action("F-14B", "bu_jdam_next")
    assert hud_banner.compact_hud_text("Use `/commands`") == "Use /commands"
    assert (
        tts_core.sanitize_for_speech("BRAA 090/15.0 temp 105C dist 42m")
        == "BRAA 090 for 15.0 temp 105 degrees Celsius dist 42 meters"
    )
    assert (
        flight_engineer.decide_engine_assist(
            FlightContext(aircraft="F-15C", airborne=True, fuel_internal=None), 0.0, 20.0
        ).reason
        == "nominal"
    )
    with pytest.raises(InvalidInputError):
        tactical.parse_tactical_tsv("1\ts1\tnan\n")
    with pytest.raises(InvalidInputError):
        tactical.parse_tactical_tsv("1\ts1\t10.0\nPLAYER\tbad\n")
    tir_dir = tmp_path / "tir"
    (tir_dir / "Profiles").mkdir(parents=True)
    (tir_dir / "Settings.xml").write_text("<LastProfile>MyFlight</LastProfile>", encoding="utf-8")
    (tir_dir / "Profiles" / "MyFlight.xml").write_text(
        "<Profile><Hotkey><Name>Center</Name><Key>123</Key><Enabled>1</Enabled>"
        "<Trap>1</Trap></Hotkey></Profile>",
        encoding="utf-8",
    )
    assert dcs_tools.check_trackir(tmp_path, "F-15C", tir_dir)["trackir_profile"] == "MyFlight.xml"
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired("ps", 15)),
    )
    tts_adapter._run_powershell("exit 0", {})
    store = ChatStore(tmp_path)
    store.save_settings(store.settings().model_copy(update={"dcs_dir": str(tmp_path)}))
    assert command_completion.suggest(store, "c1", "") == ()
    ej_tool = Tool("native", "d83", "bind", "Eject (3 times)", "Systems")
    pend = slash_commands.Prompt("F-15C", "s1", (ej_tool,), 9e9, False, "eject eject eject")
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_k: "ejected")
    assert (
        slash_commands._pending_reply(
            store,
            ("k", "c1"),
            pend,
            {"aircraft": "F-15C", "session": "s1"},
            "1",
            threading.Event(),
        )
        == "ejected"
    )
    mirror = bios_mirror.BiosMirror()
    monkeypatch.setattr(mirror, "ensure", lambda *_a: None)
    calls_m = 0

    def _obs(_mem: ExportMemory) -> bool:
        nonlocal calls_m
        calls_m += 1
        if calls_m == 1:
            mirror._frames += 1
            return False
        return True

    _snap, frames = mirror.observe_stream("s1", "F-15C", 1.0, _obs)
    assert calls_m == 2
    assert frames == 1


def test_adversarial_round1_lua_hook_safety_and_route() -> None:
    """Verify Lua hook C4 word-boundary safety & H3 45-waypoint flight key ordering."""
    runtime = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    runtime.execute(r"""
      files = {}; now = 10; multiplayer = false; paused = false
      os.time = function() return 1234 end
      os.remove = function(p) files[p] = nil; return true end
      os.rename = function(a, b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {writedir = function() return 'test/' end, mkdir = function() end}
      io.open = function(p, m)
        if m == 'r' and not files[p] then return nil end
        if m == 'w' then files[p] = '' end
        return {
          read = function(self, n) return files[p]:sub(1, n) end,
          write = function(self, ...)
            for _, v in ipairs({...}) do files[p] = files[p] .. tostring(v) end
          end,
          close = function() end
        }
      end
      Sim = {
        getRealTime = function() return now end,
        getModelTime = function() return now end,
        getPause = function() return paused end,
        setPause = function(v) paused = v end,
        isMultiplayer = function() return multiplayer end,
        exitProcess = function() end,
        makeScreenShot = function() end,
        getMissionName = function() return 'Adv Test' end,
        setUserCallbacks = function(v) callbacks = v end
      }
      local big_route = {route = {}}
      for i = 1, 45 do
        big_route.route[i] = {
          x = i, y = i, z = i, alt = 1000, spd = 200,
          name = 'WP'..i, a = 1, b = 2, c = 3, d = 4
        }
      end
      Export = {
        LoIsOwnshipExportAllowed = function() return true end,
        LoGetSelfData = function() return {Name = 'FA-18C_hornet'} end,
        LoGetIndicatedAirSpeed = function() return 145.5 end,
        LoGetAltitudeAboveGroundLevel = function() return 1200.0 end,
        LoGetRoute = function() return big_route end,
        LoSetCommand = function() end,
        GetDevice = function() return {SetCommand = function() end} end
      }
      package.loaded['Input.Data'] = {
        getProfileNameByUnitName = function(n) return n end,
        getProfileKeyCommands = function() return {
          {
            hash='h1', name='HUD Reject Switch - NORM/REJ 1',
            category='HUD', down=3001, cockpit_device_id=10, value_down=1
          },
          {
            hash='h2', name='Ejection Seat SAFE/ARMED Handle - ARMED',
            category='Right Console', down=3002, cockpit_device_id=10, value_down=1
          },
          {
            hash='h3', name='Fuel Shut-Off Valve - OPEN',
            category='Left Console', down=3003, cockpit_device_id=10, value_down=1
          },
          {
            hash='h4', name='Ejection Handle',
            category='Right Console', down=3004, cockpit_device_id=10, value_down=1
          },
        } end,
        getProfileAxisCommands = function() return {} end
      }
      function request(text)
        files['test/dcsctl\\request.txt'] = text
        now = now + 1
        callbacks.onSimulationFrame()
        return files['test/dcsctl\\status.txt']
      end
    """)
    runtime.execute(
        (Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua").read_text(
            encoding="utf-8"
        )
    )
    runtime.execute("callbacks.onSimulationStart()")
    status_txt = runtime.globals().request("1 1234-10000-0 1 10 catalog FA-18C_hornet\n")
    assert "flight.ias_mps=145.5" in status_txt
    assert "flight.altitude_agl_m=1200" in status_txt
    cat_tsv = runtime.globals().files["test/dcsctl\\catalog-FA-18C_hornet.tsv"]
    rows = {line.split("\t")[0]: line for line in cat_tsv.splitlines()[1:] if "\t" in line}
    assert "requires cockpit device adapter" not in rows["h1"]
    assert "requires cockpit device adapter" not in rows["h2"]
    assert "requires cockpit device adapter" not in rows["h3"]
    assert "requires cockpit device adapter" in rows["h4"]


def _check_live_bms_case(
    c: mission_corpus.SubsystemTestCase, bms: BmsSimPlugin, bms_ready: bool, require_all: bool
) -> tuple[object, ...] | None:
    if not bms_ready:
        return (c.case_id, "bms_not_installed", c.voice_prompt) if require_all else None
    top_bms = [(x.identifier, x.label) for x in bms.list_controls(c.voice_prompt)[:5]]
    hit_bms = [
        (ident, lbl)
        for ident, lbl in top_bms
        if any(t in f"{ident} {lbl}".lower() for t in c.expect_tokens)
    ]
    if not hit_bms:
        return (c.case_id, "bms", c.voice_prompt, c.expect_tokens, top_bms)
    if c.expect_kind == "repeat_exec":
        g_lbl = f"{hit_bms[0][1]} ({hit_bms[0][0]})"
        st = semantic_guard.evaluate_repeat_guard(c.voice_prompt, g_lbl)[0]
        if st != "satisfied":
            return (c.case_id, "bms_guard", g_lbl, st)
    return None


def _check_live_case(
    c: mission_corpus.SubsystemTestCase,
    dcs_dir: Path,
    bms: BmsSimPlugin,
    bms_ready: bool,
    no_plug: NuclearOptionPlugin,
    *,
    require_all: bool = False,
) -> tuple[object, ...] | None:
    if c.sim == "bms":
        return _check_live_bms_case(c, bms, bms_ready, require_all)
    miss: tuple[object, ...] | None = None
    if c.sim == "dcs":
        res = dcs_tools.list_commands(dcs_dir, c.voice_prompt, 0, c.aircraft)
        clean = [
            item
            for item in res["commands"]
            if not item.get("unavailable")
            and not semantic_guard.check_command_semantics(
                c.voice_prompt, item["label"], item.get("interface", "bind"), aircraft=c.aircraft
            )
            and semantic_guard.evaluate_repeat_guard(c.voice_prompt, item["label"])[0] != "mismatch"
        ]
        top = [x["label"] for x in clean[:5]]
        hit = [lbl for lbl in top if any(t in lbl.lower() for t in c.expect_tokens)]
        if not hit:
            miss = (c.case_id, c.aircraft, c.voice_prompt, c.expect_tokens, top)
        elif c.expect_kind == "repeat_exec":
            st = semantic_guard.evaluate_repeat_guard(c.voice_prompt, hit[0])[0]
            if st != "satisfied":
                miss = (c.case_id, "guard", hit[0], st)
    elif c.sim == "nuclear_option":
        top_no = [x.label for x in no_plug.list_controls(c.voice_prompt)[:5]]
        hit_no = [lbl for lbl in top_no if any(t in lbl.lower() for t in c.expect_tokens)]
        if not hit_no:
            miss = (c.case_id, "no", c.voice_prompt, c.expect_tokens, top_no)
        elif c.expect_kind == "repeat_exec":
            st = semantic_guard.evaluate_repeat_guard(c.voice_prompt, hit_no[0])[0]
            if st != "satisfied":
                miss = (c.case_id, "no_guard", hit_no[0], st)
    return miss


def test_adversarial_round2_guards_and_sim_regressions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative tests for Round 2 C2/C3/C4/H1/H2/H3/H4/H5/H6/M1/M2/M3/M4 & live carrier fixes."""
    # C2: F-16C CANOPY JETTISON T-Handle, PULL/STOW blocked unless explicitly setting 0 (STOW).
    assert (
        semantic_guard._classify_guarded_kind(
            "open canopy", "CANOPY JETTISON T-Handle, PULL/STOW", 1
        )[1]
        == "jettison"
    )
    assert (
        semantic_guard.evaluate_repeat_guard(
            "jettison, jettison", "CANOPY JETTISON T-Handle, PULL/STOW", 1
        )[0]
        == "satisfied"
    )
    assert (
        semantic_guard.evaluate_repeat_guard(
            "open canopy", "CANOPY JETTISON T-Handle, PULL/STOW", 1
        )[0]
        == "mismatch"
    )
    assert (
        semantic_guard.check_command_semantics(
            "open canopy", "CANOPY JETTISON T-Handle, PULL/STOW", "press", 1, "F-16C_50"
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.evaluate_repeat_guard("", "CANOPY JETTISON T-Handle, PULL/STOW", 0)[0]
        == "none"
    )
    # C3: 14+ DCS / BMS / NO guarded controls.
    for lbl, kind in (
        ("Weapons: Trigger Second Detent", "weapon_release"),
        ("Bomb salvo release Left", "weapon_release"),
        ("Engines Stop", "engine_cutoff"),
        ("Throttle (Left) - OFF", "engine_cutoff"),
        ("Throttle Position Lock - OFF", "engine_cutoff"),
        ("Fueldump Dump", "engine_cutoff"),
        ("ECM JETT JETT SEL Pushbutton Switch - ON", "jettison"),
        ("JETT Switch - JETT", "jettison"),
        ("FUEL: MASTER Switch - Toggle (SimToggleMasterFuel)", "engine_cutoff"),
        ("TQS: Left Throttle - Toggle IDLE/OFF (SimThrottleIdleDetentLeftToggle)", "engine_cutoff"),
        ("SimEmergencyJettison", "jettison"),
    ):
        assert semantic_guard._classify_guarded_kind("", lbl)[1] == kind
    # H2 + Live Carrier #2 & #3: fire test allowed, plural ordnance allowed, stop/walkthrough fixed.
    assert (
        semantic_guard.evaluate_repeat_guard(
            "test engine fire warning", "FIRE & OHEAT DETECT Test Button"
        )[0]
        == "none"
    )
    assert (
        semantic_guard.evaluate_repeat_guard(
            "launch an aim-120, launch an aim-120", "Weapons: Trigger Second Detent"
        )[0]
        == "satisfied"
    )
    assert semantic_guard.evaluate_repeat_guard(
        "drop two bombs, drop two bombs", "Bomb salvo release"
    ) == ("satisfied", "")
    assert (
        semantic_guard.check_command_semantics(
            "flaps down", "Flap Handle - STOP", "bind", None, "A-4E-C"
        )
        == "opposite_direction"
    )
    assert (
        semantic_guard.check_action_grounding(
            "walk me through carrier launch", "Once wheel brakes are engaged, spool up.", False
        )
        == ""
    )
    # H1: Auto-CMS works on A-4E-C and FA-18C (Center(OFF) not rejected as off!).
    fa18_tools = (
        Tool("native", "d1", "bind", "Dispense Switch - Forward(CHAFF)/Center(OFF)", "HOTAS"),
        Tool("native", "d2", "bind", "Dispense Switch - Aft(FLARE)/Center(OFF)", "HOTAS"),
    )
    a4e_tools = (
        Tool("bios", "CM_AUTO_PUSH", "press", "Press CM Auto Pushbutton", "CMS", fixed=1),
        Tool("native", "d3", "bind", "Chaff AUTO Pushbutton (ALE-29A Salvo)", "CMS"),
        Tool("native", "d4", "bind", "Flare Salvo Dump Button", "CMS"),
    )
    monkeypatch.setattr(
        dcs_tools,
        "commands",
        lambda _p, ac: fa18_tools if ac == "FA-18C_hornet" else a4e_tools,
    )
    assert (
        "Forward(CHAFF)" in auto_cms.pick_dcs_cms_commands(tmp_path, "FA-18C_hornet", "chaff")[0][1]
    )
    assert "Aft(FLARE)" in auto_cms.pick_dcs_cms_commands(tmp_path, "FA-18C_hornet", "flare")[0][1]
    assert auto_cms.pick_dcs_cms_commands(tmp_path, "A-4E-C", "both")
    assert all(
        "Salvo Dump" not in t.label for t in auto_cms._eligible_cms_tools(tmp_path, "A-4E-C")
    )
    # H6 & C3 direct plugins: NO chaff=0 never dispenses flares; direct Fire / SimPickle guarded.
    assert (
        plan_nuclear_option_cms(
            "chaff",
            ThreatState(radar_lock=True, chaff_count=0, flare_count=20, active_station="flares"),
        )
        == ()
    )
    tel_no = tmp_path / "no_tel.json"
    tel_no.write_text(
        '{"aircraft":"FS-20 Vortex","session":"no-1","airborne":true,'
        '"paused":false,"multiplayer":false}',
        encoding="utf-8",
    )
    no_p = NuclearOptionPlugin(
        telemetry_path=tel_no,
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda _b: None,
    )
    assert no_p.execute_control("Fire").startswith("Refused destructive")
    # M3: HUD tone + trace outcome classify repeat call cues cleanly.
    cue = "Repeat call required: say 'fox 2, fox 2' to fire."
    assert hud_banner.infer_hud_tone(cue) == "warn"
    assert trace_record.classify_trace_outcome(cue) == "blocked"


def test_adversarial_round2_mcp_slash_scenario_and_lua_regressions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative tests for Round 2 C1/C4/H3/H4/H5/H7/H8/M1/M2/M3-Lua/M4/M6."""
    # C1 & H8: Parsed mission Lua verifies AWACS/Tanker are valid groups & naval target != CVN.
    spec = ScenarioSpec(
        aircraft="FA-18C_hornet",
        include_awacs=True,
        include_tanker=True,
        use_carrier=True,
        ground_target="naval_ship",
    )
    parsed = lua_data.parse(
        scenario_builder.build_mission_lua(spec).replace("mission =", "return", 1)
    )
    blue_groups = parsed.at(("coalition", "blue", "country", 1, "plane", "group"))
    assert isinstance(blue_groups, dict)
    assert len(blue_groups) == 3
    for idx in (1, 2, 3):
        grp = blue_groups[idx]
        assert isinstance(grp, dict)
        assert {"groupId", "task", "route", "units"}.issubset(grp.keys())
    red_ships = parsed.at(("coalition", "red", "country", 1, "ship", "group", 1))
    assert isinstance(red_ships, dict)
    assert red_ships["x"] == pytest.approx(-332000.0)
    assert red_ships["y"] == pytest.approx(580000.0)

    # C4: MCP + dcs_tools.execute strip value=1 on no-schema fuel shut-off valve & guard empty text.
    valve = Tool("bios", "FUEL_VALVE", "press", "TOGGLE Fuel Shut-Off Valve", "Fuel", fixed=1)
    vid = dcs_tools.command_id(valve)
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _a: (valve,))
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "P-51D", "session": "s1"})
    st = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, confirm_destructive=True)
    mcp_cue = mcp_server._check_mcp_repeat_guard(st, tmp_path, vid, "P-51D", "s1", 1, "")
    assert mcp_cue is not None
    assert "Repeat call required" in mcp_cue
    with pytest.raises(InvalidInputError, match="Repeat call required"):
        dcs_tools.execute(st, vid, 1, "P-51D", "s1", threading.Event(), user_text="")
    from dcsctl.adapters import catalog_tools as cat_tools  # noqa: PLC0415

    monkeypatch.setattr(cat_tools, "execute", lambda *_a, **_k: "ok")
    assert dcs_tools.execute(
        st.model_copy(update={"confirm_destructive": False}),
        vid,
        1,
        "P-51D",
        "s1",
        threading.Event(),
        user_text="",
    ).startswith("ok")

    # H3: _step_tool filters else/button traps; _search_or_call honors enabled_sims.
    store = ChatStore(tmp_path)
    store.save_settings(st)
    monkeypatch.setattr(
        sim_assistant,
        "_search_or_call",
        lambda *_a, **_k: {
            "aircraft": "A-4E-C",
            "session": "s1",
            "commands": [
                {"id": "c1", "label": "Flap Handle - DOWN else STOP", "interface": "bind"},
                {"id": "c2", "label": "Press Test Button", "interface": "set_state"},
                {"id": "c3", "label": "Flap Handle - DOWN", "interface": "bind"},
            ],
        },
    )
    disc: dict[str, tuple[str, str, str, str]] = {}
    _m, _l, res = sim_assistant._step_tool(
        store,
        st,
        {"function": {"name": "search_commands", "arguments": '{"query":"flaps"}'}},
        "",
        True,
        disc,
        threading.Event(),
        "flaps down",
    )
    assert [r["id"] for r in res["commands"]] == ["c3"]
    assert list(disc.keys()) == ["c3"]
    monkeypatch.undo()
    monkeypatch.setattr(sim_registry, "list_active_sim_controls", lambda *_a, **_k: None)
    with pytest.raises(InvalidInputError, match="No active simulator"):
        sim_assistant._search_or_call(
            st.model_copy(update={"enabled_sims": ("bms",)}),
            "search_commands",
            {"query": "gear"},
            "gear down",
        )
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {"sim": "bms", "aircraft": "F-16C_50", "session": "b1", "commands": []},
    )
    assert (
        sim_assistant._search_or_call(
            st.model_copy(update={"enabled_sims": ("bms",)}),
            "search_commands",
            {"query": "gear"},
            "gear down",
        )["sim"]
        == "bms"
    )
    # H4: /where with commands_enabled=False passes allow_send=False; /unhighlight gated.
    st_off = ChatStore(tmp_path / "off")
    hl_calls: list[bool] = []

    def _fake_hl(*_a: object, **kw: object) -> str:
        hl_calls.append(bool(kw.get("allow_send")))
        return "info"

    monkeypatch.setattr(cockpit_ops, "highlight_switch", _fake_hl)
    slash_commands._backseater_slash(tmp_path, "F-16C_50", "where", "master arm", store=st_off)
    assert hl_calls == [False]
    assert (
        slash_commands._backseater_slash(tmp_path, "F-16C_50", "unhighlight", "", store=st_off)
        == "Enable cockpit commands in Settings first."
    )
    assert (
        "multiplayer"
        in (
            slash_commands._backseater_slash(
                tmp_path,
                "F-16C_50",
                "unhighlight",
                "",
                state={"multiplayer": "true"},
                store=store,
            )
            or ""
        ).lower()
    )


def test_adversarial_round2_concurrency_and_lua_regressions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative tests for Round 2 H5/H7/M1/M2/M3-Lua/M6 concurrency & Lua hook parity."""
    store = ChatStore(tmp_path)
    st = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, confirm_destructive=True)
    store.save_settings(st)
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "P-51D", "session": "s1"})
    # H5: highlight waits with bounded wait_timeout > 0.
    seen_timeouts: list[float] = []

    def _fake_locked(_p: Path, line: str, **kw: object) -> tuple[int, dict[str, str]]:
        seen_timeouts.append(float(str(kw.get("wait_timeout", 0.0))))
        return 1, {"request_seq": "1", "last": line}

    monkeypatch.setattr(dcs_runtime, "send_locked_request", _fake_locked)
    highlight.send_highlight(tmp_path, 1, "PNT_1")
    highlight.clear_highlight(tmp_path, 1)
    assert seen_timeouts == [1.5, 1.5]
    # M1: command_completion.suggest releases _lock while calling dcs_tools.commands.
    lock_free: list[bool] = []

    def _cmds_check(_p: Path, _a: str) -> tuple[Tool, ...]:
        acquired = command_completion._lock.acquire(blocking=False)
        if acquired:
            command_completion._lock.release()
        lock_free.append(acquired)
        return (Tool("native", "d1", "bind", "Master Arm", "Weapons"),)

    command_completion._cache.clear()
    monkeypatch.setattr(dcs_tools, "commands", _cmds_check)
    command_completion.suggest(store, "c1", "/ma")
    assert lock_free == [True]
    # M2/M4: FlightEngineer resets on session change; sim_registry wraps ValueError.
    fe = fe_adapter.FlightEngineerController()
    fe._last_alert_at["dcs:old"] = 1.0
    fe._session = "dcs:old"
    monkeypatch.setattr(
        sim_registry,
        "resolve_active_flight_state",
        lambda *_a, **_k: (None, FlightContext(aircraft="F-15C", session="new"), ThreatState()),
    )
    fe.step(
        st.model_copy(update={"auto_engine_management": True}),
        threading.Event(),
        now=10.0,
    )
    assert fe._session == "dcs:new"
    assert "dcs:old" not in fe._last_alert_at
    # H7 + M3-Lua + M6: 10023 excluded + Lua warn parity + onSimulationStop rotation.
    fake_f14 = tmp_path / "f14"
    (fake_f14 / "Mods/aircraft/F14/Cockpit").mkdir(parents=True)
    (fake_f14 / "Mods/aircraft/F14/Cockpit/command_defs.lua").write_text(
        "PROXY_JESTER_EJECT_RIO = 10023,\nPROXY_JESTER_BREAK_LOCK = 10025,\n", encoding="utf-8"
    )
    j_ids = {b.identifier for b in native_commands.jester_catalogue("F-14B", fake_f14)}
    assert "10023" not in j_ids
    assert "10025" in j_ids
    lua_chat_src = (
        Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-chat-hook.lua"
    ).read_text(encoding="utf-8")
    assert "'repeat call required'" in lua_chat_src
    lua_hook_src = (
        Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua"
    ).read_text(encoding="utf-8")
    assert "number ~= 10023" in lua_hook_src
    # M6: verify onSimulationStop rotates session and resets request_seq to 0 in Lua 5.1.
    rt = import_module("lupa.lua51").LuaRuntime(unpack_returned_tuples=True)
    rt.execute(r"""
      files = {}; now = 10
      os.time = function() return 9999 end
      os.remove = function(p) files[p] = nil; return true end
      os.rename = function(a, b) files[b] = files[a]; files[a] = nil; return true end
      lfs = {writedir = function() return 't/' end, mkdir = function() end}
      io.open = function(p, m)
        if m == 'r' and not files[p] then return nil end
        if m == 'w' then files[p] = '' end
        return {
          read = function(self, n) return files[p]:sub(1, n) end,
          write = function(self, ...)
            for _, v in ipairs({...}) do files[p] = files[p] .. tostring(v) end
          end,
          close = function() end
        }
      end
      Sim = {
        getRealTime = function() return now end,
        getModelTime = function() return now end,
        getPause = function() return false end,
        setPause = function() end,
        isMultiplayer = function() return false end,
        exitProcess = function() end,
        makeScreenShot = function() end,
        getMissionName = function() return 'M' end,
        setUserCallbacks = function(v) callbacks = v end
      }
      Export = { LoIsOwnshipExportAllowed = function() return true end }
    """)
    rt.execute(lua_hook_src)
    rt.execute("callbacks.onSimulationStart()")
    s_before = rt.globals().files["t/dcsctl\\status.txt"]
    rt.execute("callbacks.onSimulationStop()")
    s_after = rt.globals().files["t/dcsctl\\status.txt"]
    sess_b = next(ln for ln in s_before.splitlines() if ln.startswith("session="))
    sess_a = next(ln for ln in s_after.splitlines() if ln.startswith("session="))
    assert sess_a != sess_b
    assert "request_seq=0" in s_after


def test_adversarial_round2_runtime_mirror_and_registry_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover H5 expected_session ack, M2 BiosMirror connect-stop race, and M4 ValueError wrap."""
    st_seq = iter(
        [
            {"session": "wrong", "request_seq": "9"},
            {"session": "s1", "request_seq": "0"},
            {"session": "s1", "request_seq": "1"},
        ]
    )
    monkeypatch.setattr(dcs_runtime, "send_request", lambda *_a, **_k: 1)
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: next(st_seq))
    got_seq, got_st = dcs_runtime.send_locked_request(
        tmp_path, "ping", expected_session="s1", wait_timeout=1.0, wait_interval=0.001
    )
    assert got_seq == 1
    assert got_st["session"] == "s1"
    assert dcs_runtime.send_locked_request(tmp_path, "ping", wait_timeout=0.0) == (1, {})

    closed_socks: list[bool] = []

    class _DummySock:
        def close(self) -> None:
            closed_socks.append(True)

    m_stop = threading.Event()

    def _connect_and_stop(_addr: object, _t: float) -> _DummySock:
        m_stop.set()
        return _DummySock()

    bm = bios_mirror.BiosMirror(connect_fn=_connect_and_stop)  # type: ignore[arg-type]
    bm._run(m_stop)
    assert closed_socks == [True]
    assert bm._sock is None

    class _ErrPlug:
        sim_id = "bms"
        display_name = "BMS"

        def read_state(self) -> tuple[FlightContext, ThreatState]:
            return FlightContext(sim="bms", aircraft="F-16C_50", session="b1"), ThreatState()

        def list_controls(self, *_a: object, **_k: object) -> list[object]:
            return []

        def execute_control(self, *_a: object, **_k: object) -> str:
            raise ValueError("boom_bms")

    monkeypatch.setattr(sim_registry, "load_plugin", lambda _sid: _ErrPlug())
    with pytest.raises(InvalidInputError, match="boom_bms"):
        sim_registry.execute_sim_control("sim:bms:SimGear", ("bms",))


def test_live_installed_catalogs_chucks_180_case_ranking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify control & repeat_exec rows against read-only copy of installed DCS/BMS/NO catalogs."""
    dcs_src = launcher.resolve_profile(None, "")
    src_dcsctl = dcs_src / "dcsctl"
    if not (src_dcsctl / "catalog-F-14B.tsv").is_file():
        pytest.skip("Installed DCS catalogs not present on this host")

    # Copy ONLY catalog-*.tsv and BIOS JSONs (never status.txt!) so pytest never touches live DCS.
    ro_dcsctl = tmp_path / "dcsctl"
    ro_dcsctl.mkdir(parents=True)
    available_ac: set[str] = set()
    for tsv in src_dcsctl.glob("catalog-*.tsv"):
        shutil.copy2(tsv, ro_dcsctl / tsv.name)
        available_ac.add(tsv.stem.removeprefix("catalog-"))
    src_bios = dcs_src / "Scripts" / "DCS-BIOS" / "doc" / "json"
    if src_bios.is_dir():
        ro_bios = tmp_path / "Scripts" / "DCS-BIOS" / "doc" / "json"
        ro_bios.mkdir(parents=True)
        for jf in src_bios.glob("*.json"):
            shutil.copy2(jf, ro_bios / jf.name)

    orig_commands = dcs_tools.commands
    orig_keymap = dcs_tools.load_keybind_map
    cmd_cache: dict[tuple[Path, str], tuple[Tool, ...]] = {}
    km_cache: dict[tuple[Path, str], dict[str, tuple[str, ...]]] = {}

    def _cached_commands(profile: Path, aircraft: str) -> tuple[Tool, ...]:
        key = (profile, aircraft)
        if key not in cmd_cache:
            cmd_cache[key] = orig_commands(profile, aircraft)
        return cmd_cache[key]

    def _cached_keymap(profile: Path, aircraft: str) -> dict[str, tuple[str, ...]]:
        key = (profile, aircraft)
        if key not in km_cache:
            km_cache[key] = orig_keymap(profile, aircraft)
        return km_cache[key]

    monkeypatch.setattr(dcs_tools, "commands", _cached_commands)
    monkeypatch.setattr(dcs_tools, "load_keybind_map", _cached_keymap)
    monkeypatch.setattr(
        dcs_tools, "identity", lambda _p: (_ for _ in ()).throw(InvalidInputError("offline"))
    )
    require_all = os.environ.get("JOKER_REQUIRE_ALL_CATALOGS") == "1"
    bms = BmsSimPlugin()
    bms_ready = bms.detect_install() is not None
    no_plug = NuclearOptionPlugin()
    if require_all:
        assert bms_ready, "JOKER_REQUIRE_ALL_CATALOGS=1 requires Falcon BMS installation."
        assert no_plug.detect_install() is not None, (
            "JOKER_REQUIRE_ALL_CATALOGS=1 requires Nuclear Option installation."
        )
    misses = [
        miss
        for c in mission_corpus.build_chucks_subsystem_matrix()
        if c.expect_kind in ("control", "repeat_exec")
        and (c.sim != "dcs" or require_all or c.aircraft in available_ac)
        and (
            miss := _check_live_case(c, tmp_path, bms, bms_ready, no_plug, require_all=require_all)
        )
        is not None
    ]
    assert misses == [], f"Live catalog ranking misses: {misses}"


def test_adversarial_round3_negation_and_engine_feed_guards() -> None:
    """Cover Round 3/4 semantic guard fixes R3-H1, R3-H2, R4-H1, and R4-M2."""
    # R3-H1 + R4-M2: hard negators & Whisper punctuation ALWAYS block even with valid cockpit verbs.
    for phrase in (
        "stop",
        "cancel",
        "don't stop the engine",
        "do not stop tracking",
        "no, cancel lock",
        "no. cancel lock",
        "nope, stop engine, stop engine",
        "cancel lock, cancel that",
        "stop engine, cancel that",
    ):
        assert semantic_guard.is_question_or_negated_action(phrase) == "negated", phrase
    for ok_phrase in (
        "stop engine, stop engine",
        "stop engines, stop engines",
        "cancel master caution",
    ):
        assert semantic_guard.is_question_or_negated_action(ok_phrase) == "", ok_phrase

    # R3-H2 + R4-H1: discrete OFF/CUT OFF guarded at value=None; multi-state slash-enums allowed.
    for lbl in (
        "ENGINE FEED Knob - OFF",
        "FUEL: ENG FEED Knob - OFF (SimEngFeedOff)",
        "Mixture - IDLE CUT OFF",
        "Throttle - CUT OFF",
    ):
        assert semantic_guard.is_destructive_request("", lbl) == "destructive_command_blocked", lbl
        assert semantic_guard.evaluate_repeat_guard("", lbl)[0] == "repeat_required", lbl
    assert semantic_guard.is_destructive_request("", "ENGINE FEED Knob - NORM") == ""
    assert (
        semantic_guard.is_destructive_request(
            "engine feed norm", "ENGINE FEED Knob, OFF/NORM/AFT/FWD", 1
        )
        == ""
    )
    assert (
        semantic_guard.evaluate_repeat_guard(
            "engine feed norm", "ENGINE FEED Knob, OFF/NORM/AFT/FWD"
        )[0]
        == "none"
    )
    assert (
        semantic_guard.is_destructive_request("", "ENGINE FEED Knob, OFF/NORM/AFT/FWD", 0)
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request("", "Mixture Control Select IDLE CUT OFF/RUN", 1)
        == ""
    )
    assert semantic_guard.is_destructive_request("", "Fuel Shut-Off Valve", 1) == ""


def test_adversarial_round3_slash_hash_and_coach_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover Round 3 slash_commands fixes R3-M1 and R3-M2."""
    # R3-M1: two-step /<hash> value prompt clears prompt.user_text (never stores raw 20-char hash).
    dcs_dir = tmp_path / "dcs"
    (dcs_dir / "dcsctl").mkdir(parents=True)
    store = ChatStore(tmp_path / "chat.db")
    store.save_settings(
        store.settings().model_copy(update={"dcs_dir": str(dcs_dir), "cockpit_commands": True})
    )
    val_tool = Tool(
        source="bios",
        interface="set_state",
        identifier="FUEL_VALVE",
        label="Fuel Shut-Off Valve",
        category="Fuel",
        value_schema='{"type": "integer", "minimum": 0, "maximum": 1}',
    )
    cmd_id = dcs_tools.command_id(val_tool)
    monkeypatch.setattr(
        dcs_tools,
        "identity",
        lambda _p: {"aircraft": "F-16C_50", "session": "s3", "multiplayer": "false"},
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _a: (val_tool,))
    seen_user_texts: list[str] = []

    def _fake_exec(*_a: object, user_text: str = "", **_k: object) -> dict[str, object]:
        seen_user_texts.append(user_text)
        return {"ok": True}

    monkeypatch.setattr(dcs_tools, "execute", _fake_exec)
    prompt_reply = slash_commands.reply(store, "c1", f"/{cmd_id}", threading.Event())
    assert prompt_reply
    assert "enter value:" in prompt_reply
    done_reply = slash_commands.reply(store, "c1", "1", threading.Event())
    assert done_reply
    assert seen_user_texts == [""]

    # R3-M2: /coach never sends 3D highlights when commands_enabled=False or in multiplayer.
    hl_calls: list[str] = []

    def _fake_hl(*_a: object, **_k: object) -> str:
        hl_calls.append("hl")
        return "PNT_1"

    def _fake_clear(*_a: object, **_k: object) -> int:
        hl_calls.append("clear")
        return 1

    monkeypatch.setattr(coach, "highlight_for_step", _fake_hl)
    monkeypatch.setattr(highlight, "clear_highlight", _fake_clear)
    ro_store = ChatStore(tmp_path / "ro.db")
    ro_store.save_settings(
        ro_store.settings().model_copy(update={"dcs_dir": str(dcs_dir), "cockpit_commands": False})
    )
    out_start = slash_commands._backseater_slash(
        dcs_dir,
        "F-16C_50",
        "coach",
        "cold_start",
        chat_key=("ro", "c1"),
        session="s3",
        state={"multiplayer": "false"},
        store=ro_store,
    )
    assert out_start
    assert "Coach started:" in out_start
    out_stop = slash_commands._backseater_slash(
        dcs_dir,
        "F-16C_50",
        "coach",
        "stop",
        chat_key=("ro", "c1"),
        session="s3",
        state={"multiplayer": "false"},
        store=ro_store,
    )
    assert out_stop == "Coach session stopped."
    assert hl_calls == []
    # Multiplayer also suppresses highlights even when commands_enabled=True.
    mp_start = slash_commands._backseater_slash(
        dcs_dir,
        "F-16C_50",
        "coach",
        "cold_start",
        chat_key=("mp", "c1"),
        session="s3",
        state={"multiplayer": "true"},
        store=store,
    )
    assert mp_start
    assert "Coach started:" in mp_start
    assert (
        slash_commands._backseater_slash(
            dcs_dir,
            "F-16C_50",
            "coach",
            "stop",
            chat_key=("mp", "c1"),
            session="s3",
            state={"multiplayer": "true"},
            store=store,
        )
        == "Coach session stopped."
    )
    assert hl_calls == []

    # Live Suite 2 catch: cockpit-ops / Jester tools must NEVER hijack guarded weapon calls.
    with pytest.raises(ValueError, match="execute_command"):
        sim_assistant._ops_tool(
            store,
            store.settings(),
            "command_jester",
            {"action": "wpn_attk_man"},
            threading.Event(),
            "c1",
            "pickle, pickle",
        )
    # Live Suite 4 catch: search_commands strips mechanical/non-radar lock traps on P-51D.
    monkeypatch.setattr(
        sim_assistant,
        "_search_or_call",
        lambda *_a, **_k: {
            "aircraft": "P-51D",
            "session": "s3",
            "commands": [
                {
                    "id": "lock1",
                    "label": "Stick lock in the Neutral Position",
                    "interface": "bind",
                }
            ],
        },
    )
    _, _, res = sim_assistant._step_tool(
        store,
        store.settings(),
        {"function": {"name": "search_commands", "arguments": '{"query": "lock"}'}},
        "k",
        False,
        {},
        threading.Event(),
        user_text="lock him up",
    )
    assert res["commands"] == []


def test_pr74_greptile_p1_su25_and_rank() -> None:
    """Cover P1-1, P1-2 (Su-25 vs Su-25T), and P1-4 (single-letter rank_commands)."""
    su25_caps = aircraft_modules.capabilities_for_aircraft("Su-25")
    su25t_caps = aircraft_modules.capabilities_for_aircraft("Su-25T")
    assert not su25_caps.has_tgp
    assert su25_caps.has_ag_lock
    assert su25t_caps.has_tgp
    assert su25t_caps.has_ag_lock
    assert "tgp_lgb" not in {w.workflow_id for w in workflows.list_workflow_specs("Su-25")}
    assert "tgp_lgb" in {w.workflow_id for w in workflows.list_workflow_specs("Su-25T")}
    su25_spec = ScenarioSpec(aircraft="Su-25", situation="tgp_lgb_strike")
    su25_prompts = mission_corpus.build_mission_prompts(su25_spec)
    assert "laser designator on" in su25_prompts
    assert all("shkval" not in p.lower() for p in su25_prompts)
    su25_probes = mission_corpus.build_tiered_probes(su25_spec)
    assert su25_probes[0].expected_intent == "laser_arm_on"
    assert all("shkval" not in p.spoken_text.lower() for p in su25_probes)

    items = [
        SimpleNamespace(label="Navigation lights", category="Lights", interface="bind"),
        SimpleNamespace(label="Landing Gear", category="Gear", interface="bind"),
    ]
    assert [x.label for x in dcs_tools.rank_commands(items, "N")] == ["Navigation lights"]
    assert len(dcs_tools.rank_commands(items, "a")) == 2


def test_pr74_greptile_p1_atc_toggle_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover P1-3: Hornet & BMS approach ATC toggle refuses repeat disengage & resets."""
    hornet_plan = flight_engineer.plan_power_mode("FA-18C_hornet", "approach")
    assert hornet_plan.steps[0].note == "toggle_autothrottle"
    assert "toggled" in hornet_plan.summary
    assert "engaged" in flight_engineer.plan_power_mode("A-4E-C", "approach").summary
    fe_adapter._toggled_autothrottle.clear()
    dcs_calls: list[str] = []
    stop = threading.Event()
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    atc_tool = Tool("native", "d3037", "bind", "ATC Engage/Disengage Switch", "HOTAS")
    thr_tool = Tool("axis", "axis_a2004cdnil", "axis", "Throttle Both", "Axis", '{"type":"number"}')
    monkeypatch.setattr(
        dcs_tools, "identity", lambda _p: {"aircraft": "FA-18C_hornet", "session": "s_atc"}
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (atc_tool, thr_tool))

    def _rec_dcs(_s: object, cid: str, *_a: object, **_k: object) -> str:
        dcs_calls.append(cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _rec_dcs)
    assert "toggled" in fe_adapter.execute_power_mode(settings, "approach", stop)
    assert "already sent this session" in fe_adapter.execute_power_mode(settings, "approach", stop)
    assert len(dcs_calls) == 1
    fe_adapter.execute_power_mode(settings, "combat", stop)
    fe_adapter._toggled_autothrottle.update({("dcs", f"ac:{i}") for i in range(64)})
    assert "toggled" in fe_adapter.execute_power_mode(settings, "approach", stop)
    assert len(dcs_calls) == 3

    bms_calls: list[str] = []
    bms_ctrls = [
        SimpleNamespace(identifier="SimF18ThrottleATC", bindings=("T",)),
        SimpleNamespace(identifier="AFABFull", bindings=("F",)),
    ]
    fake_bms = SimpleNamespace(display_name="Falcon BMS", list_controls=lambda *_a, **_k: bms_ctrls)
    bms_ctx = FlightContext(sim="bms", aircraft="FA-18C", session="bms_atc")
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda *_a: (fake_bms, bms_ctx, None))

    def _rec_bms(cid: str, *_a: object, **_k: object) -> str:
        bms_calls.append(cid)
        return "sent"

    monkeypatch.setattr(sim_registry, "execute_sim_control", _rec_bms)
    bms_settings = ChatSettings(enabled_sims=("bms",), cockpit_commands=True)
    assert "toggled" in fe_adapter.execute_power_mode(bms_settings, "approach", stop)
    assert "already sent this session" in fe_adapter.execute_power_mode(
        bms_settings, "approach", stop
    )
    fe_adapter.execute_power_mode(bms_settings, "combat", stop)
    assert "toggled" in fe_adapter.execute_power_mode(bms_settings, "approach", stop)
    assert len(bms_calls) == 3
    fe_adapter._toggled_autothrottle.clear()


def test_pr74_greptile_p2_coach_negation_and_live_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover P2-1, P2-8, P2-9, P2-10, and P2-11 (coach cleanup, negation, live checks, laser)."""
    hl_events: list[str] = []

    def _box_step(*_a: object, **_k: object) -> str:
        hl_events.append("box")
        return "PNT_1"

    def _clear_step(*_a: object, **_k: object) -> int:
        hl_events.append("clear")
        return 1

    monkeypatch.setattr(coach, "highlight_for_step", _box_step)
    monkeypatch.setattr(highlight, "clear_highlight", _clear_step)
    coach_store = ChatStore(tmp_path / "coach_toggle.db")
    coach_store.save_settings(
        coach_store.settings().model_copy(
            update={"dcs_dir": str(tmp_path), "cockpit_commands": True}
        )
    )
    started = slash_commands._backseater_slash(
        tmp_path,
        "F-16C_50",
        "coach",
        "cold_start",
        chat_key=("p2_1", "c1"),
        session="s1",
        state={"multiplayer": "false"},
        store=coach_store,
    )
    assert started is not None
    assert "Coach started:" in started
    coach_store.save_settings(coach_store.settings().model_copy(update={"cockpit_commands": False}))
    stopped = slash_commands._backseater_slash(
        tmp_path,
        "F-16C_50",
        "coach",
        "stop",
        chat_key=("p2_1", "c1"),
        session="s1",
        state={"multiplayer": "false"},
        store=coach_store,
    )
    assert stopped == "Coach session stopped and 3D highlight cleared."
    assert hl_events == ["box", "clear"]

    for neg in (
        "stop, stop tracking",
        "stop tracking, stop",
        "stop firing and stop tracking",
        "cancel, cancel master caution",
        "cancel master caution, cancel",
    ):
        assert semantic_guard.is_question_or_negated_action(neg) == "negated", neg
    assert semantic_guard.is_question_or_negated_action("flaps stop") == ""

    gear_case = next(
        c
        for c in mission_corpus.build_chucks_subsystem_matrix()
        if c.case_id == "f16_flight_gear_dn"
    )
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a, **_k: {
            "commands": [
                {"label": "LG Handle - UP/DN", "interface": "bind", "unavailable": "use gear up"},
                {"label": "LG Handle - UP", "interface": "bind", "unavailable": ""},
            ]
        },
    )
    assert _check_live_case(gear_case, tmp_path, BmsSimPlugin(), False, NuclearOptionPlugin())
    bms_case = next(c for c in mission_corpus.build_chucks_subsystem_matrix("bms"))
    assert _check_live_case(
        bms_case, tmp_path, BmsSimPlugin(), False, NuclearOptionPlugin(), require_all=True
    ) == (bms_case.case_id, "bms_not_installed", bms_case.voice_prompt)

    click_tgp = mission_corpus.build_tiered_probes(
        ScenarioSpec(aircraft="F-16C_50", situation="tgp_lgb_strike")
    )[0]
    assert click_tgp.expected_intent == "laser_arm_on"
    bad_l = mission_corpus.evaluate_debug_delta(
        click_tgp,
        click_tgp.spoken_text,
        "laser arm on",
        "Master Arm Switch armed.",
        {"request_seq": "1"},
        {"request_seq": "2"},
    )
    assert not bad_l.matched_expectation
    assert bad_l.delta_reason == "wrong_laser_control"
    ok_l = mission_corpus.evaluate_debug_delta(
        click_tgp,
        click_tgp.spoken_text,
        "laser arm on",
        "LTD/R Switch armed.",
        {"request_seq": "1"},
        {"request_seq": "2"},
    )
    assert ok_l.matched_expectation


def test_pr74_greptile_p2_highlight_and_tts_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover P2-12 (highlight timeout/rejection) and P2-13 (TTS failed WAV synthesis guard)."""
    monkeypatch.setattr(dcs_runtime, "send_locked_request", lambda *_a, **_k: (1, {}))
    with pytest.raises(IoError, match="acknowledge"):
        highlight.send_highlight(tmp_path, 1, "PNT_1")
    with pytest.raises(IoError, match="acknowledge"):
        highlight.clear_highlight(tmp_path, 1)
    monkeypatch.setattr(
        dcs_runtime,
        "send_locked_request",
        lambda *_a, **_k: (2, {"last": "rejected: multiplayer"}),
    )
    with pytest.raises(InvalidInputError, match="rejected: multiplayer"):
        highlight.send_highlight(tmp_path, 1, "PNT_1")
    with pytest.raises(InvalidInputError, match="rejected: multiplayer"):
        highlight.clear_highlight(tmp_path, 1)

    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0))
    assert tts_adapter._run_powershell("exit 0", {}) is True
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1))
    assert tts_adapter._run_powershell("exit 1", {}) is False
    monkeypatch.setattr("sys.platform", "win32")

    def _fail_ps_writing_partial(_script: str, env: dict[str, str]) -> bool:
        if "DCSCTL_TTS_WAV" in env:
            Path(env["DCSCTL_TTS_WAV"]).write_bytes(b"RIFF_PARTIAL")
        return False

    monkeypatch.setattr(tts_adapter, "_run_powershell", _fail_ps_writing_partial)
    tts_adapter.WindowsSapiBackend(radio_effect=True).speak("test radio")


def test_pr74_greptile_followup_coach_laser_and_scripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover Greptile pass-2 P2s: coach non-stall, retryable stop, and laser-off guard."""
    # 1. Highlight failure during /coach start does NOT stall text instructions.
    monkeypatch.setattr(
        coach, "send_highlight", lambda *_a, **_k: (_ for _ in ()).throw(IoError("busy"))
    )
    monkeypatch.setattr(
        coach, "clear_highlight", lambda *_a, **_k: (_ for _ in ()).throw(IoError("busy"))
    )
    out = slash_commands._coach_slash(
        tmp_path, ("f1", "c1"), "F-16C_50", "s1", "cold_start", allow_highlight=True
    )
    assert "Coach started:" in out

    # 2. Failed /coach stop clear keeps session so retry clears box even with commands disabled.
    clear_attempts = 0

    def _flaky_clear(*_a: object, **_k: object) -> int:
        nonlocal clear_attempts
        clear_attempts += 1
        if clear_attempts == 1:
            raise IoError("bridge busy")
        return 1

    monkeypatch.setattr(coach, "highlight_for_step", lambda *_a, **_k: "PNT_42")
    monkeypatch.setattr(highlight, "clear_highlight", _flaky_clear)
    slash_commands._coach_slash(
        tmp_path, ("f2", "c1"), "F-16C_50", "s1", "cold_start", allow_highlight=True
    )
    with pytest.raises(IoError, match="bridge busy"):
        slash_commands._coach_slash(
            tmp_path, ("f2", "c1"), "F-16C_50", "s1", "stop", allow_highlight=False
        )
    retried = slash_commands._coach_slash(
        tmp_path, ("f2", "c1"), "F-16C_50", "s1", "stop", allow_highlight=False
    )
    assert retried == "Coach session stopped and 3D highlight cleared."
    assert clear_attempts == 2

    # 3. Laser probe rejects disarming ('LASER ARM Switch - OFF.') as wrong_laser_control.
    lz = mission_corpus.PilotProbe(
        tier="simple", spoken_text="Hey Joker, laser arm on", expected_intent="laser_arm_on"
    )
    disarmed = mission_corpus.evaluate_debug_delta(
        lz,
        lz.spoken_text,
        "laser arm on",
        "LASER ARM Switch - OFF.",
        {"request_seq": "1"},
        {"request_seq": "2"},
    )
    assert not disarmed.matched_expectation
    assert disarmed.delta_reason == "wrong_laser_control"


def test_pr74_greptile_followup_build_script_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover scripts/build.py _docker_daemon_ready, _dotnet_test_tfm, and cmd_all skip."""
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("joker_build_cov_test", repo / "scripts/build.py")
    assert spec is not None
    assert spec.loader is not None
    build_mod: Any = importlib.util.module_from_spec(spec)
    sys.modules["joker_build_cov_test"] = build_mod
    spec.loader.exec_module(build_mod)

    monkeypatch.setattr(build_mod.shutil, "which", lambda _x: None)
    assert build_mod._docker_daemon_ready() is False
    monkeypatch.setattr(build_mod.shutil, "which", lambda _x: "docker")
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0)
    )
    assert build_mod._docker_daemon_ready() is True
    monkeypatch.setattr(
        build_mod.subprocess,
        "run",
        lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired("docker", 5)),
    )
    assert build_mod._docker_daemon_ready() is False
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout="10.0.301\n")
    )
    assert build_mod._dotnet_test_tfm("dotnet") == "net10.0"
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout="dev\n")
    )
    assert build_mod._dotnet_test_tfm("dotnet") == "net8.0"
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: (_ for _ in ()).throw(OSError("missing"))
    )
    assert build_mod._dotnet_test_tfm("dotnet") == "net8.0"
    ran_steps: list[str] = []

    def _rec(name: str) -> Any:
        def _fn(_o: object) -> None:
            ran_steps.append(name)

        return _fn

    monkeypatch.setattr(build_mod, "cmd_check", _rec("check"))
    monkeypatch.setattr(build_mod, "cmd_lua_lint", _rec("lua"))
    monkeypatch.setattr(build_mod, "cmd_wheel", _rec("wheel"))
    monkeypatch.setattr(build_mod, "cmd_mutations", _rec("mut"))
    monkeypatch.setattr(build_mod, "cmd_plugin", _rec("plugin"))
    monkeypatch.setattr(build_mod.shutil, "which", lambda _x: None)
    monkeypatch.setattr(build_mod, "_docker_daemon_ready", lambda: False)
    build_mod.cmd_all(build_mod.BuildOptions())
    assert ran_steps == ["check", "wheel", "mut", "plugin"]


def test_pr74_greptile_followup_bench_check_and_lfm_script() -> None:
    """Cover benchmark_lfm_vs_cloud, check_assistant_commands, and start_lfm.ps1 guards."""
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    repo = Path(__file__).resolve().parents[1]

    def _load(name: str, rel: str) -> Any:
        spec = importlib.util.spec_from_file_location(name, repo / rel)
        assert spec is not None
        assert spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    bench = _load("joker_bench_cov_test", "scripts/benchmark_lfm_vs_cloud.py")
    cms_case = {"id": "compound_cms_msl", "expect": "Auto countermeasures"}
    assert not bench._check_outcome(
        cms_case,
        "Auto countermeasures enabled, but I couldn't read your missiles.",
        [],
        auto_cms_on=True,
    )
    assert not bench._check_outcome(
        cms_case, "Auto countermeasures enabled. No missiles remaining.", [], auto_cms_on=True
    )
    assert bench._check_outcome(
        cms_case, "Auto countermeasures enabled. 2xAIM-9X ready.", [], auto_cms_on=True
    )

    chk = _load("joker_chk_cov_test", "scripts/check_assistant_commands.py")
    assert not chk.verdict(
        "none",
        r"fuel|lb|kg|%|internal|tank",
        [("reply", "Repeat call required: say 'fuel' twice.")],
    )
    assert not chk.verdict(
        "none",
        r"fuel|lb|kg|%|internal|tank",
        [("reply", "Command not confirmed.")],
    )
    assert chk.verdict("none", r"fuel|lb|kg|%|internal|tank", [("reply", "Internal fuel 3200 lb.")])

    ps1 = (repo / "scripts" / "start_lfm.ps1").read_text(encoding="utf-8")
    assert "LFM2.5-1.2B-Instruct-Q4_K_M.gguf" in ps1
    assert "mmproj*" in ps1
    assert "*lfm*" in ps1
