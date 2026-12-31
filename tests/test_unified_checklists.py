# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit and branch-coverage tests for unified coach+auto checklists and active TWS radar plan."""

from __future__ import annotations

import threading
import types
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import (
    chat_ui,
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    highlight,
    sim_registry,
    world_state,
)
from dcsctl.assists import auto_radar, checklist_runner, combat_profiles, winchester
from dcsctl.core.assists import FlightContext, ThreatState
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.guided_coach import (
    CoachSession,
    CoachStep,
    build_coach_session,
    check_coach_step_done,
    list_coach_procedures,
)
from dcsctl.core.tactical import TacticalContact, TacticalSnapshot, compute_radar_plan


def test_compute_radar_plan_tws_acm_and_gimbal_warnings() -> None:
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        contacts=(
            TacticalContact(
                name="b1", type_name="MiG-29A", coalition=1, x=37040.0, y=9000.0, z=0.0
            ),
            TacticalContact(name="b2", type_name="Su-27", coalition=1, x=0.0, y=1000.0, z=55560.0),
            TacticalContact(name="sam1", type_name="SA-2", coalition=1, x=5000.0, y=0.0, z=0.0),
        ),
    )
    p0 = compute_radar_plan(snap, 0.0, 0.0, 0.0, 10000.0, 0)
    assert p0["count"] == 2
    assert p0["recommended_mode"] == "TWS"
    assert p0["recommended_range_nm"] == 40
    assert int(str(p0["elev_pulses"])) > 0
    assert p0["need_turn"] == ""

    # Stepping to target_index=1 selects the 90 deg right bandit -> gimbal turn warning!
    p1 = compute_radar_plan(snap, 0.0, 0.0, 0.0, 10000.0, 1)
    assert isinstance(p1["active"], dict)
    assert p1["active"]["name"] == "b2"
    assert "Outside radar gimbal" in str(p1["need_turn"])

    # Close-in single bandit -> ACM mode; empty contacts -> count 0.
    wvr = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        contacts=(
            TacticalContact(name="c1", type_name="Su-27", coalition=1, x=5000.0, y=3000.0, z=0.0),
        ),
    )
    assert compute_radar_plan(wvr, 0.0, 0.0, 0.0, 10000.0)["recommended_mode"] == "ACM"
    assert (
        compute_radar_plan(TacticalSnapshot(session="s1", model_time_s=1.0), 0.0, 0.0, 0.0, 0.0)[
            "count"
        ]
        == 0
    )


def test_all_aircraft_checklists_and_list_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for ac, sim in (
        ("FA-18C_hornet", "dcs"),
        ("F-16C_50", "dcs"),
        ("F-14BU", "dcs"),
        ("F-15C", "dcs"),
        ("Su-27", "dcs"),
        ("A-4E-C", "dcs"),
        ("P-51D", "dcs"),
        ("F-22A", "dcs"),
        ("F-16C_50", "bms"),
        ("FS-41", "nuclear_option"),
    ):
        procs = list_coach_procedures(ac, sim)
        assert len(procs) >= 4
        assert build_coach_session(ac, "landing", "s1", "auto", sim) is not None

    assert list_coach_procedures("UnknownJet") == []
    assert check_coach_step_done(
        CoachStep(step_index=0, title="S", instruction="S", flight_check="speed<250"),
        {},
        FlightContext(ias_kt=190.0),
    )
    assert check_coach_step_done(
        CoachStep(step_index=0, title="R", instruction="R", flight_check="rpm>=60"),
        {},
        FlightContext(rpm_pct=65.0),
    )
    assert check_coach_step_done(
        CoachStep(step_index=0, title="SB", instruction="SB", flight_check="speedbrake_out"),
        {},
        FlightContext(speedbrake_out=True),
    )
    assert check_coach_step_done(
        CoachStep(step_index=0, title="SB", instruction="SB", flight_check="speedbrake_in"),
        {},
        FlightContext(speedbrake_out=False),
    )

    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {"aircraft": "FA-18C_hornet", "session": "s1"},
    )
    listed = world_state.handle_coach_tool(tmp_path, {"action": "list"})
    assert "lock_next_target" in listed
    assert "No executable checklists" in world_state.handle_coach_tool(
        tmp_path, {"action": "list", "aircraft": "UnknownJet"}
    )


def test_coach_auto_skip_satisfied_and_status_pill_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_state.reset_world_engine()
    world_state.reset_coach_controller()
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a, **_k: 1)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "PNT_ARM")
    eng = world_state.get_world_engine()
    eng.record_sample(
        FlightContext(aircraft="FA-18C_hornet", session="s1", airborne=True, ias_kt=350.0),
        ThreatState(),
    )
    monkeypatch.setattr(
        eng,
        "read_dcs_bios_values",
        lambda _p, _ac, _s, fields: (
            {"MASTER_MODE_AA_LT": 1} if "MASTER_MODE_AA_LT" in fields else {}
        ),
    )
    ctrl = world_state.get_coach_controller()
    # Step 1 (Master Mode A/A) is already ON -> skips straight to Step 2 (Master Arm ARM)!
    msg = ctrl.start(tmp_path, "FA-18C_hornet", "aa_lock", "s1", mode="coach")
    assert "Step 2/6 (Master Arm ARM)" in msg
    assert ctrl.next_target_index("s1") == 0
    assert ctrl.next_target_index("s1") == 1
    assert ctrl.next_target_index("s2") == 0

    win = object.__new__(chat_ui.ChatWindow)
    tag = win._active_sim_tag()
    assert "FA-18C_hornet" in tag
    assert "CHECKLIST 2/6" in tag

    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_execute_checklist_auto_radar_slew_jester_and_bms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcsctl_dir = tmp_path / "dcsctl"
    dcsctl_dir.mkdir()
    (dcsctl_dir / "tactical.tsv").write_text(
        "1\ts1\t100.0\n"
        "PLAYER\t2\tPlayer\n"
        "CONTACT\tMig1\tMiG-29A\t1\t37040.0\t9000.0\t0.0\t0.0\t0.0\t0.0\n"
        "CONTACT\tSu1\tSu-27\t1\t0.0\t1000.0\t55560.0\t0.0\t0.0\t0.0\n",
        encoding="utf-8",
    )
    status = {
        "aircraft": "FA-18C_hornet",
        "session": "s1",
        "model_time": "100.0",
        "flight.self.Position.x": "0.0",
        "flight.self.Position.z": "0.0",
        "flight.self.Heading": "0.0",
        "flight.altitude_msl_m": "3048.0",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: status)
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a, **_k: 1)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "PNT_1")

    fake_tools = [
        types.SimpleNamespace(
            label="Master Mode Button - A/A", category="HUD", interface="bind", unavailable=""
        ),
        types.SimpleNamespace(
            label="Radar Elevation Control Up", category="HOTAS", interface="bind", unavailable=""
        ),
        types.SimpleNamespace(
            label="Radar Elevation Control Down", category="HOTAS", interface="bind", unavailable=""
        ),
        types.SimpleNamespace(
            label="Undesignate/Nose Wheel Steer Switch",
            category="HOTAS",
            interface="bind",
            unavailable="",
        ),
        types.SimpleNamespace(
            label="Sensor Control Switch - Right",
            category="HOTAS",
            interface="bind",
            unavailable="",
        ),
        types.SimpleNamespace(
            label="HMD OFF/BRT Knob", category="HUD", interface="set_state", unavailable=""
        ),
    ]
    executed: list[tuple[str, Any]] = []

    def _rec_exec(_s: Any, cid: str, val: Any, *_a: Any) -> str:
        executed.append((cid, val))
        return "ok"

    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: f"id:{t.label}")
    monkeypatch.setattr(dcs_tools, "execute", _rec_exec)

    world_state.reset_world_engine()
    world_state.reset_coach_controller()
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    stop = threading.Event()

    # Auto lock_next_target: runs TWS L&S step on Hornet at 20 NM and steps to Bandit #1, then #2!
    out1 = checklist_runner.handle_checklist_tool(
        settings, {"action": "start", "procedure": "lock_next_target", "coach_mode": "auto"}, stop
    )
    assert "Executed checklist Hornet TWS Multi-Track" in out1
    assert any(tok in out1 for tok in ("TWS ", "BVR AACQ Lock", "TWS L&S Stepped"))
    assert "Bandit #1/2 MiG-29A" in out1

    out2 = checklist_runner.handle_checklist_tool(
        settings, {"action": "start", "procedure": "lock_next_target", "coach_mode": "auto"}, stop
    )
    assert "Bandit #2/2 Su-27" in out2
    assert "Outside radar gimbal" in out2

    # Coach -> "do_it" override executes remaining steps automatically!
    world_state.get_coach_controller().start(tmp_path, "FA-18C_hornet", "lock_next_target", "s1")
    out_do = checklist_runner.handle_checklist_tool(settings, {"action": "do_it"}, stop)
    assert "Executed checklist" in out_do
    assert "No active guided coaching" in checklist_runner.handle_checklist_tool(
        settings, {"action": "do_it"}, stop
    )


def test_checklist_auto_bms_and_world_state_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_state.reset_coach_controller()
    world_state.reset_world_engine()
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a, **_k: 1)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "")
    stop = threading.Event()

    # Disabled commands raises ValueError.
    off_settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=False)
    coach = build_coach_session("FA-18C_hornet", "aa_lock", "s1", "auto")
    assert coach is not None
    with pytest.raises(ValueError, match="Enable cockpit commands"):
        checklist_runner.execute_checklist_auto(off_settings, coach, stop)

    # Missing procedure or unknown aircraft in auto start.
    on_settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, enabled_sims=("dcs", "bms")
    )
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: None)
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda *_a, **_k: None)
    with pytest.raises(ValueError, match="requires a procedure"):
        checklist_runner.handle_checklist_tool(
            on_settings, {"action": "start", "coach_mode": "auto"}, stop
        )
    assert "No executable checklist" in checklist_runner.handle_checklist_tool(
        on_settings,
        {"action": "start", "procedure": "aa_lock", "aircraft": "UnknownJet", "coach_mode": "auto"},
        stop,
    )

    # BMS optional-sim resolution + sim: dispatch + non-DCS start branch.
    bms_sent: list[str] = []

    def _rec_bms(cid: str, *_a: Any, **_k: Any) -> str:
        bms_sent.append(cid)
        return "ok"

    fake_plug = types.SimpleNamespace(sim_id="bms", display_name="Falcon BMS 4.38")
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda *_a, **_k: (
            fake_plug,
            FlightContext(sim="bms", aircraft="F-16C_50", session="bms-1"),
            ThreatState(),
        ),
    )
    monkeypatch.setattr(sim_registry, "execute_sim_control", _rec_bms)
    bms_out = checklist_runner.handle_checklist_tool(
        on_settings,
        {"action": "start", "procedure": "lock_next_target", "coach_mode": "auto"},
        stop,
    )
    assert "BMS F-16C TWS Step" in bms_out
    assert bms_sent == ["sim:bms:SimICPAA", "sim:bms:SimTMSRight", "sim:bms:SimTMSUp"]
    assert "Step 1/3" in world_state.get_coach_controller().start(
        tmp_path, "F-16C_50", "lock_next_target", "bms-1", sim="bms"
    )

    # World state: skip ALL steps to completion + handle_coach_tool start with live aircraft lookup.
    world_state.get_world_engine().record_sample(
        FlightContext(aircraft="F-15C", session="s-done", airborne=True, gear_down=True),
        ThreatState(),
    )
    all_done_session = CoachSession(
        procedure_id="p",
        title="AllDone",
        aircraft="F-15C",
        session="s-done",
        steps=(CoachStep(step_index=0, title="Air", instruction="A", flight_check="airborne"),),
    )
    skipped = world_state.get_coach_controller()._skip_satisfied_steps(tmp_path, all_done_session)
    assert skipped.completed is True
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {"aircraft": "F-15C", "session": "s-done"},
    )
    started = world_state.handle_coach_tool(tmp_path, {"action": "start", "procedure": "landing"})
    assert "Navigation Mode" in started
    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_checklist_auto_jester_slew_and_error_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_state.reset_coach_controller()
    world_state.reset_world_engine()
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a, **_k: 1)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "")
    stop = threading.Event()
    on_settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)

    # Jester step, blank query, zero elev, missing optional tool, bad alt.
    jester_calls: list[str] = []

    def _rec_jester(_s: Any, act: str, _st: Any) -> str:
        jester_calls.append(act)
        return "ok"

    monkeypatch.setattr(cockpit_ops, "send_jester", _rec_jester)
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [])
    custom = CoachSession(
        procedure_id="aa_lock",
        title="Custom",
        aircraft="F-14B",
        session="s1",
        mode="auto",
        steps=(
            CoachStep(step_index=0, title="Already", instruction="A", flight_check="airborne"),
            CoachStep(step_index=1, title="Blank", instruction="B", command_query=""),
            CoachStep(
                step_index=2,
                title="ZeroElev",
                instruction="Z",
                command_query="Elev",
                command_value="auto_elev",
            ),
            CoachStep(
                step_index=3,
                title="NoTool",
                instruction="N",
                command_query="MissingControl",
                optional=True,
            ),
            CoachStep(step_index=4, title="Jester", instruction="J", command_query="jester:wcs_on"),
        ),
    )
    world_state.get_world_engine().record_sample(
        FlightContext(aircraft="F-14B", session="s1", airborne=True), ThreatState()
    )
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {
            "aircraft": "F-14B",
            "session": "s1",
            "model_time": "10.0",
            "flight.self.Position.x": "0.0",
            "flight.self.Position.z": "0.0",
            "flight.self.Heading": "0.0",
            "flight.altitude_msl_m": "bad",
            "flight.altitude_agl_m": "1000.0",
        },
    )
    (tmp_path / "dcsctl").mkdir(exist_ok=True)
    (tmp_path / "dcsctl" / "tactical.tsv").write_text(
        "1\ts1\t10.0\nPLAYER\t2\tP\n", encoding="utf-8"
    )
    out_c = checklist_runner.execute_checklist_auto(on_settings, custom, stop)
    assert "Already (ok)" in out_c
    assert "Jester" in out_c
    assert jester_calls == ["wcs_on"]

    # Optional failure skipped, required failure raised, missing elev tool, set_state int value.
    with pytest.raises(DcsctlError, match="radar elevation"):
        checklist_runner._execute_elev_slew(on_settings, custom, custom.steps[2], 2, stop)
    monkeypatch.setattr(
        cockpit_ops, "send_jester", lambda *_a: (_ for _ in ()).throw(DcsctlError("boom"))
    )
    opt_fail = CoachSession(
        procedure_id="p",
        title="Opt",
        aircraft="F-14B",
        session="s1",
        mode="auto",
        steps=(
            CoachStep(
                step_index=0,
                title="OptJ",
                instruction="J",
                command_query="jester:wcs_on",
                optional=True,
            ),
        ),
    )
    assert "no controls required" in checklist_runner.execute_checklist_auto(
        on_settings, opt_fail, stop
    )
    req_fail = CoachSession(
        procedure_id="p",
        title="Req",
        aircraft="F-14B",
        session="s1",
        mode="auto",
        steps=(
            CoachStep(
                step_index=0,
                title="ReqJ",
                instruction="J",
                command_query="jester:wcs_on",
                optional=False,
            ),
        ),
    )
    with pytest.raises(DcsctlError, match="boom"):
        checklist_runner.execute_checklist_auto(on_settings, req_fail, stop)

    # Read radar plan with no tactical file or no bridge status returns None.
    (tmp_path / "dcsctl" / "tactical.tsv").unlink()
    assert combat_profiles._read_dcs_radar_plan(tmp_path, 0) is None
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: None)
    assert combat_profiles._read_dcs_radar_plan(tmp_path, 0) is None
    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_checklist_step_bios_and_fc3_gear_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    on_settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    # set_state numeric value dispatch + exact bios_field/bios_target + FC3 gear_state matching.
    ss_tool = types.SimpleNamespace(
        identifier="HMD_OFF_BRT",
        label="HMD OFF/BRT Knob",
        category="HUD",
        interface="set_state",
        value_schema='{"type":"integer"}',
        unavailable="",
    )
    flap_bios = types.SimpleNamespace(
        identifier="FLAP_SW",
        label="FLAP Switch",
        category="Flight Control",
        interface="set_state",
        value_schema='{"type":"integer"}',
        unavailable="",
    )
    gear_bind = types.SimpleNamespace(
        identifier="GEAR_DN",
        label="Landing Gear Handle - DOWN",
        category="Gear",
        interface="bind",
        value_schema="",
        unavailable="",
    )
    fc3_gear = types.SimpleNamespace(
        source="native",
        identifier="d431pnilunilcdnilvdnilvpnilvunil",
        label="Landing Gear Down",
        category="Systems",
        interface="bind",
        value_schema="",
        unavailable="use gear up or gear down",
    )
    seen_ss: list[tuple[str, Any]] = []

    def _rec_ss(_s: Any, cid: str, val: Any, *_a: Any) -> str:
        seen_ss.append((cid, val))
        return "ok"

    monkeypatch.setattr(
        dcs_tools, "commands", lambda _p, _ac: [ss_tool, flap_bios, gear_bind, fc3_gear]
    )
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: f"id:{t.identifier}")
    monkeypatch.setattr(dcs_tools, "execute", _rec_ss)
    hornet_coach = CoachSession(
        procedure_id="aa_lock", title="H", aircraft="FA-18C_hornet", session="s1", mode="auto"
    )
    checklist_runner._execute_checklist_step(
        on_settings,
        hornet_coach,
        CoachStep(
            step_index=0,
            title="HMD",
            instruction="HMD",
            command_query="HMD OFF/BRT Knob",
            command_value="45000",
        ),
        None,
        stop,
    )
    checklist_runner._execute_checklist_step(
        on_settings,
        hornet_coach,
        CoachStep(
            step_index=1,
            title="Flaps",
            instruction="Flaps",
            command_query="FLAP Switch - FULL",
            bios_field="FLAP_SW",
            bios_target="0",
        ),
        None,
        stop,
    )
    checklist_runner._execute_checklist_step(
        on_settings,
        hornet_coach,
        CoachStep(
            step_index=2,
            title="Gear",
            instruction="Gear",
            command_query="Landing Gear Handle - DOWN",
        ),
        None,
        stop,
    )
    assert seen_ss == [("id:HMD_OFF_BRT", 45000), ("id:FLAP_SW", 0), ("id:GEAR_DN", None)]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [fc3_gear])
    f15_tool, _ = combat_profiles._pick_dcs_step_tool(tmp_path, "F-15C", "Landing Gear Down")
    assert f15_tool is fc3_gear
    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_hornet_tws_fallback_stores_and_winchester_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock  # noqa: PLC0415

    from dcsctl.core.routing_gate import match_local_shortcut  # noqa: PLC0415

    # 1) Zero-regex rule: match_local_shortcut never regex-parses pilot speech.
    for phrase in ("lock both banded", "lock up the second bandied", "next bandage"):
        assert match_local_shortcut(phrase) == ("", "")

    # 2) Declarative weapon resolution falls back cleanly across Hornet, Viper, Tomcat, FC3.
    world_state.reset_world_engine()
    world_state.get_world_engine().record_sample(
        FlightContext(aircraft="FA-18C_hornet", session="s1", stores="2xAIM-9X"),
        ThreatState(),
    )
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: None)
    assert (
        checklist_runner._resolve_weapon_step_query(tmp_path, "FA-18C_hornet", "Select AMRAAM")
        == "Select Sidewinder"
    )
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {
            "aircraft": "FA-18C_hornet",
            "session": "s1",
            "flight.payload.stores": "none",
        },
    )
    assert (
        checklist_runner._resolve_weapon_step_query(tmp_path, "FA-18C_hornet", "Select AMRAAM")
        == "Select Gun"
    )
    f14_prof = combat_profiles.combat_profile_for("F-14A-135-GR")
    assert f14_prof is not None
    assert (
        combat_profiles.select_best_weapon_query(f14_prof, "2xAIM-9L", 4.0)
        == "Weapon Selector Sidewinder Missiles"
    )
    f15_prof = combat_profiles.combat_profile_for("Su-27")
    assert f15_prof is not None
    assert combat_profiles.select_best_weapon_query(f15_prof, "none", 10.0) == "Cannon"

    # 3) Universal closed-loop step_radar_grid_search drives Hornet BVR -> WACQ fallback + aspect.
    fake_tools = [
        types.SimpleNamespace(label=lbl, category="HOTAS", interface="bind", unavailable="")
        for lbl in (
            "Right MDI PB 5",
            "Right MDI PB 13",
            "Right MDI PB 6",
            "Sensor Control Switch - Right",
            "Sensor Control Switch - Fwd",
            "Sensor Control Switch - Left",
            "Sensor Control Switch - Aft",
            "Select Sparrow",
            "Select Sidewinder",
            "Select Gun",
            "Target Management Switch - Up",
            "Target Management Switch - Right",
            "MSL STEP Button",
            "DOGFIGHT/Missile Override Switch - DOGFIGHT",
        )
    ]
    executed: list[str] = []

    def _rec_cmd(_s: Any, cid: str, *_a: Any) -> str:
        executed.append(cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.label)
    monkeypatch.setattr(dcs_tools, "execute", _rec_cmd)
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {
            "aircraft": "FA-18C_hornet",
            "session": "s-tws",
            "flight.payload.stores": "2xAIM-120C, 2xAIM-9X",
        },
    )
    lock_checks = iter([False, False, False, False, False, True])
    monkeypatch.setattr(
        combat_profiles, "read_aircraft_lock_state", lambda *_a: next(lock_checks, True)
    )
    fast_stop = MagicMock(spec=threading.Event)
    fast_stop.is_set.return_value = False
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    coach = CoachSession(
        procedure_id="aa_lock", title="AA", aircraft="FA-18C_hornet", session="s-tws", mode="auto"
    )
    hornet_prof = combat_profiles.combat_profile_for("FA-18C_hornet")
    assert hornet_prof is not None
    monkeypatch.setattr(combat_profiles, "_read_dcs_radar_plan", lambda *_a: None)
    lbl_mid, diag_mid = auto_radar._run_closed_loop_radar_lock(
        settings,
        coach,
        tmp_path,
        hornet_prof,
        fast_stop,
        initial_plan={
            "count": 1,
            "recommended_mode": "RWS",
            "recommended_range_nm": 20,
            "elev_pulses": 0,
            "active": {"range_nm": 8.8, "aspect": "DRAGGING", "speed_kt": 460},
            "need_turn": "",
        },
    )
    assert lbl_mid == "Wide WACQ 10 NM Lock"
    assert "Solver cells:" in diag_mid
    assert "DRAGGING (cold) 460 kt" in diag_mid
    assert "Sensor Control Switch - Right" in executed
    assert "Sensor Control Switch - Left" in executed
    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_multi_aircraft_winchester_auto_weapon_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock  # noqa: PLC0415

    fake_tools = [
        types.SimpleNamespace(label=lbl, category="HOTAS", interface="bind", unavailable="")
        for lbl in ("Select Sparrow", "Select Sidewinder", "Select Gun", "MSL STEP Button")
    ]
    executed: list[str] = []
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: fake_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.label)

    def _rec_win(_s: Any, cid: str, *_a: Any) -> str:
        executed.append(cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _rec_win)
    fast_stop = MagicMock(spec=threading.Event)
    fast_stop.is_set.return_value = False
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)

    # Multi-aircraft Winchester auto weapon switcher (Hornet + F-16C!).
    combat_profiles.reset_winchester_state()
    cur_status = {
        "aircraft": "FA-18C_hornet",
        "session": "s-win",
        "flight.payload.stores": "1xAIM-120C, 2xAIM-7M, 2xAIM-9X",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: cur_status)
    monkeypatch.setattr(combat_profiles, "_read_dcs_radar_plan", lambda *_a: None)
    assert winchester.check_winchester_weapon_switch(settings, fast_stop) is None
    assert executed == []
    cur_status["flight.payload.stores"] = "2xAIM-7M, 2xAIM-9X"
    assert (
        winchester.check_winchester_weapon_switch(settings, fast_stop)
        == "Winchester AMRAAM — switched to Sparrow."
    )
    assert executed == ["Select Sparrow"]
    cur_status["flight.payload.stores"] = "none"
    assert (
        winchester.check_winchester_weapon_switch(settings, fast_stop)
        == "Winchester missiles — Guns selected."
    )
    assert executed == ["Select Sparrow", "Select Gun"]
    # Also verify F-16C Viper Winchester switching works through the exact same declarative table!
    executed.clear()
    cur_status["aircraft"] = "F-16C_50"
    cur_status["session"] = "s-viper"
    cur_status["flight.payload.stores"] = "2xAIM-120C, 2xAIM-9X"
    assert winchester.check_winchester_weapon_switch(settings, fast_stop) is None
    cur_status["flight.payload.stores"] = "2xAIM-9X"
    assert (
        winchester.check_winchester_weapon_switch(settings, fast_stop)
        == "Winchester AMRAAM — switched to Sidewinder."
    )
    assert executed == ["MSL STEP Button"]
    combat_profiles.reset_winchester_state()
    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_universal_radar_solver_modes_and_world_carrier_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock  # noqa: PLC0415

    # 1) world_state surfaces BOTH real SHIP carrier ('STN') and nearest land AIRDROME ('Batumi').
    tdir = tmp_path / "dcsctl"
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "tactical.tsv").write_text(
        "1\ts-ship\t10.0\n"
        "PLAYER\t2\tFord 1-1\n"
        "AIRBASE\tSTN\t2\t-37040.0\t0.0\t0.0\tSHIP\n"
        "AIRBASE\tBatumi\t2\t18520.0\t0.0\t0.0\tAIRDROME\n"
        "CONTACT\tsu24\tSu-24M\t1\t18520.0\t5000.0\t0.0\t220.0\t0.0\t0.0\n",
        encoding="utf-8",
    )
    tac_txt, b_nm, _, _ = world_state._parse_dcs_tactical_details(
        tmp_path,
        {
            "session": "s-ship",
            "model_time": "10.0",
            "flight.self.Position.x": "0.0",
            "flight.self.Position.z": "0.0",
            "flight.self.Heading": "0.0",
        },
    )
    assert "Carrier: STN (20.0 nm, brg 180)." in tac_txt
    assert "Nearest friendly: Batumi (10.0 nm, brg 000)." in tac_txt
    assert b_nm == 10.0

    # 2) _run_closed_loop_radar_lock handles ACM VACQ, gimbal, search_sweep, TWS, and elev.
    tools = [
        types.SimpleNamespace(
            label=lbl,
            category="HOTAS",
            interface="set_state" if lbl == "THROTTLE_RADAR_ELEV" else "bind",
            identifier="THROTTLE_RADAR_ELEV" if lbl == "THROTTLE_RADAR_ELEV" else lbl,
            value_schema="0..65535" if lbl == "THROTTLE_RADAR_ELEV" else "",
            unavailable="",
        )
        for lbl in (
            "Right MDI PB 5",
            "Right MDI PB 13",
            "Right MDI PB 6",
            "Sensor Control Switch - Right",
            "Sensor Control Switch - Fwd",
            "Sensor Control Switch - Aft",
            "Sensor Control Switch - Left",
            "THROTTLE_RADAR_ELEV",
            "Target Lock",
            "Scan Zone Up",
        )
    ]
    executed: list[str] = []
    bios_sent: list[tuple[str, str]] = []
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.label)

    def _rec_solv(_s: Any, cid: str, *_a: Any) -> str:
        executed.append(cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _rec_solv)
    from dcsctl.adapters import catalog_actions  # noqa: PLC0415

    monkeypatch.setattr(catalog_actions, "_send", lambda k, v: bios_sent.append((k, v)))
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {
            "aircraft": "FA-18C_hornet",
            "session": "s-solv",
            "flight.payload.stores": "2xAIM-120C, 2xAIM-9X",
        },
    )
    monkeypatch.setattr(combat_profiles, "read_aircraft_lock_state", lambda *_a: False)
    monkeypatch.setattr(combat_profiles, "_read_dcs_radar_plan", lambda *_a: None)
    fast_stop = MagicMock(spec=threading.Event)
    fast_stop.is_set.return_value = False
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    h_prof = combat_profiles.combat_profile_for("FA-18C_hornet")
    assert h_prof is not None
    coach = CoachSession(
        procedure_id="aa_lock", title="AA", aircraft="FA-18C_hornet", session="s-solv", mode="auto"
    )
    # Close ACM -> Step 0 tries VACQ, escalates to Helmet HACQ if unlocked across grid cells.
    lbl_acm, diag_acm = auto_radar._run_closed_loop_radar_lock(
        settings,
        coach,
        tmp_path,
        h_prof,
        fast_stop,
        initial_plan={
            "count": 1,
            "recommended_mode": "ACM",
            "recommended_range_nm": 10,
            "elev_pulses": 0,
            "active": {"range_nm": 3.2},
            "need_turn": "",
        },
    )
    assert "Sensor Control Switch - Aft" in executed
    assert lbl_acm == "Helmet HACQ"
    assert "ACM:10:0" in diag_acm
    # Close gimbal -> Helmet HACQ; far gimbal -> heading turn callout
    lbl_hacq, _ = auto_radar._run_closed_loop_radar_lock(
        settings,
        coach,
        tmp_path,
        h_prof,
        fast_stop,
        initial_plan={
            "count": 1,
            "need_turn": "Turn right 090",
            "active": {"range_nm": 10.0, "bearing_deg": 90},
        },
    )
    assert lbl_hacq == "Helmet HACQ"
    lbl_far, _ = auto_radar._run_closed_loop_radar_lock(
        settings,
        coach,
        tmp_path,
        h_prof,
        fast_stop,
        initial_plan={
            "count": 1,
            "need_turn": "Turn right 090",
            "active": {"range_nm": 45.0, "bearing_deg": 90},
        },
    )
    assert lbl_far == "Turn right 090"
    # Search sweep when 0 hostiles
    lbl_sw, _ = auto_radar._run_closed_loop_radar_lock(
        settings, coach, tmp_path, h_prof, fast_stop, initial_plan={"count": 0}
    )
    assert lbl_sw == "Radar Search Sweep"
    # BVR TWS AUTO multi-track with elevation pulse through BIOS axis
    lbl_tws, _ = auto_radar._run_closed_loop_radar_lock(
        settings,
        coach,
        tmp_path,
        h_prof,
        fast_stop,
        initial_plan={
            "count": 2,
            "recommended_mode": "TWS",
            "recommended_range_nm": 40,
            "elev_pulses": 1,
            "active": {"range_nm": 22.0, "aspect": "HOT", "speed_kt": 500},
            "need_turn": "",
        },
    )
    assert lbl_tws == "TWS AUTO Multi-Track (L&S + DT2)"
    assert ("THROTTLE_RADAR_ELEV", "65535") in bios_sent
    # Discrete elevation slew on F-15C
    f15_prof = combat_profiles.combat_profile_for("F-15C")
    assert f15_prof is not None
    combat_profiles._apply_solver_elev(
        settings,
        CoachSession(procedure_id="aa_lock", title="AA", aircraft="F-15C", session="s1"),
        f15_prof,
        1,
        fast_stop,
    )
    assert "Scan Zone Up" in executed
    world_state.reset_coach_controller()
    world_state.reset_world_engine()
