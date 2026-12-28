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
    flight_engineer,
    highlight,
    sim_registry,
    world_state,
)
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
    assert "Step 2/5 (Master Arm ARM)" in msg
    assert ctrl.next_target_index("s1") == 0
    assert ctrl.next_target_index("s1") == 1
    assert ctrl.next_target_index("s2") == 0

    win = object.__new__(chat_ui.ChatWindow)
    tag = win._active_sim_tag()
    assert "FA-18C_hornet" in tag
    assert "CHECKLIST 2/5" in tag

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

    # Auto lock_next_target: slews elevation UP and steps to Bandit #1, then #2!
    out1 = flight_engineer.handle_checklist_tool(
        settings, {"action": "start", "procedure": "lock_next_target", "coach_mode": "auto"}, stop
    )
    assert "Executed checklist Hornet TWS Multi-Track" in out1
    assert "Elev Up x" in out1
    assert "Bandit #1/2 MiG-29A" in out1

    out2 = flight_engineer.handle_checklist_tool(
        settings, {"action": "start", "procedure": "lock_next_target", "coach_mode": "auto"}, stop
    )
    assert "Bandit #2/2 Su-27" in out2
    assert "Outside radar gimbal" in out2

    # Coach -> "do_it" override executes remaining steps automatically!
    world_state.get_coach_controller().start(tmp_path, "FA-18C_hornet", "lock_next_target", "s1")
    out_do = flight_engineer.handle_checklist_tool(settings, {"action": "do_it"}, stop)
    assert "Executed checklist" in out_do
    assert "No active guided coaching" in flight_engineer.handle_checklist_tool(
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
        flight_engineer.execute_checklist_auto(off_settings, coach, stop)

    # Missing procedure or unknown aircraft in auto start.
    on_settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, enabled_sims=("dcs", "bms")
    )
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: None)
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda *_a, **_k: None)
    with pytest.raises(ValueError, match="requires a procedure"):
        flight_engineer.handle_checklist_tool(
            on_settings, {"action": "start", "coach_mode": "auto"}, stop
        )
    assert "No executable checklist" in flight_engineer.handle_checklist_tool(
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
    bms_out = flight_engineer.handle_checklist_tool(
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
    out_c = flight_engineer.execute_checklist_auto(on_settings, custom, stop)
    assert "Already (ok)" in out_c
    assert "Jester" in out_c
    assert jester_calls == ["wcs_on"]

    # Optional failure skipped, required failure raised, missing elev tool, set_state int value.
    with pytest.raises(DcsctlError, match="radar elevation"):
        flight_engineer._execute_elev_slew(on_settings, custom, custom.steps[2], 2, stop)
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
    assert "no controls required" in flight_engineer.execute_checklist_auto(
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
        flight_engineer.execute_checklist_auto(on_settings, req_fail, stop)

    # Read radar plan with no tactical file or no bridge status returns None.
    (tmp_path / "dcsctl" / "tactical.tsv").unlink()
    assert flight_engineer._read_dcs_radar_plan(tmp_path, 0) is None
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: None)
    assert flight_engineer._read_dcs_radar_plan(tmp_path, 0) is None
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
    flight_engineer._execute_checklist_step(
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
    flight_engineer._execute_checklist_step(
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
    flight_engineer._execute_checklist_step(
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
    f15_tool, _ = flight_engineer._pick_dcs_step_tool(tmp_path, "F-15C", "Landing Gear Down")
    assert f15_tool is fc3_gear
    world_state.reset_coach_controller()
    world_state.reset_world_engine()
