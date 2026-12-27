# SPDX-License-Identifier: GPL-3.0-or-later
"""Exhaustive Chuck's Guide & installed-manual subsystem verification across all 27 profiles."""

from __future__ import annotations

import zipfile
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest

import dcsctl
from dcsctl.adapters import dcs_tools, sim_assistant
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core import (
    aircraft_modules,
    clickable,
    control_index,
    crew_ai,
    flight_engineer,
    lua_data,
    mission_corpus,
    routing_gate,
    scenario_builder,
    semantic_guard,
    voice,
    workflows,
)
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.scenario_builder import ScenarioSpec
from dcsctl.sims import bms as bms_mod
from dcsctl.sims.bms import BmsSimPlugin
from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin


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
    runtime.execute(Path("src/dcsctl/lua/dcsctl-hook.lua").read_text(encoding="utf-8"))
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


def test_live_installed_catalogs_chucks_180_case_ranking() -> None:
    """Verify every control & repeat_exec row against real installed DCS/BMS/NO catalogs."""
    dcs_dir = Path.home() / "Saved Games" / "DCS"
    if not (dcs_dir / "dcsctl" / "catalog-F-14B.tsv").is_file():
        pytest.skip("Installed DCS catalogs not present on this host")

    bms = BmsSimPlugin()
    no_plug = NuclearOptionPlugin(bindings={b.name: b for b in DEFAULT_BINDINGS})
    misses: list[tuple[object, ...]] = []
    for c in mission_corpus.build_chucks_subsystem_matrix():
        if c.expect_kind not in ("control", "repeat_exec"):
            continue
        if c.sim == "dcs":
            res = dcs_tools.list_commands(dcs_dir, c.voice_prompt, 0, c.aircraft)
            clean = [
                item
                for item in res["commands"]
                if not semantic_guard.check_command_semantics(
                    c.voice_prompt, item["label"], item.get("interface", "bind"), c.aircraft
                )
                and semantic_guard.evaluate_repeat_guard(c.voice_prompt, item["label"])[0]
                != "mismatch"
            ]
            top = [x["label"] for x in clean[:5]]
            matched = [lbl for lbl in top if any(t in lbl.lower() for t in c.expect_tokens)]
            if not matched:
                misses.append((c.case_id, c.aircraft, c.voice_prompt, c.expect_tokens, top))
            elif c.expect_kind == "repeat_exec":
                st, _msg = semantic_guard.evaluate_repeat_guard(c.voice_prompt, matched[0])
                if st not in ("allow", "satisfied"):
                    misses.append((c.case_id, "guard", matched[0], st))
        elif c.sim == "bms":
            top_bms = [(x.identifier, x.label) for x in bms.list_controls(c.voice_prompt)[:5]]
            if not any(
                any(t in f"{ident} {lbl}".lower() for t in c.expect_tokens)
                for ident, lbl in top_bms
            ):
                misses.append((c.case_id, "bms", c.voice_prompt, c.expect_tokens, top_bms))
        elif c.sim == "nuclear_option":
            top_no = [x.label for x in no_plug.list_controls(c.voice_prompt)[:5]]
            if not any(any(t in lbl.lower() for t in c.expect_tokens) for lbl in top_no):
                misses.append((c.case_id, "no", c.voice_prompt, c.expect_tokens, top_no))
    assert misses == [], f"Live catalog ranking misses: {misses}"
