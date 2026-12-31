# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit and branch-coverage tests for Batch 5 features (vector, command tree, coach, HUD, BMS)."""

from __future__ import annotations

import math
import struct
import threading
import tkinter as tk
import types
from concurrent.futures import Future
from pathlib import Path
from tkinter import ttk
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    bios_mirror,
    chat_ui,
    dcs_runtime,
    dcs_tools,
    flight_observation,
    highlight,
    hud_overlay,
    sim_assistant,
    sim_registry,
    tactical,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.assists import auto_cms
from dcsctl.core.assists import FlightContext, ThreatState, parse_dcs_flight_state
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosOutput
from dcsctl.core.command_tree import (
    classify_command_branches,
    commands_in_branch,
    list_command_branches,
    resolve_branch_id,
)
from dcsctl.core.dcsbios import ACFT_NAME, ExportMemory
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.flight_phase import classify_flight_phase
from dcsctl.core.guided_coach import (
    CoachSession,
    CoachStep,
    advance_coach_session,
    build_coach_session,
    check_coach_step_done,
    format_coach_prompt,
)
from dcsctl.core.tactical import (
    TacticalContact,
    TacticalEvent,
    TacticalSnapshot,
    TacticalWaypoint,
    compute_vector,
    find_player_shot_threats,
    is_ground_threat,
    parse_tactical_tsv,
)
from dcsctl.core.voice import clean_transcript
from dcsctl.sims.bms import (
    LIGHTBIT2_LAUNCH,
    MISCBIT_RALT_VALID,
    BmsFlightData,
    BmsFlightData2,
    BmsIntellivibeData,
    BmsKeyBinding,
    BmsSimPlugin,
    format_rwr_picture,
    parse_shared_memory_bytes,
)


def _bios_pkt(address: int, data: bytes) -> bytes:
    if len(data) % 2:
        data += b"\x00"
    return struct.pack("<HH", address, len(data)) + data


def test_tactical_waypoints_and_compute_vector() -> None:
    raw = (
        "1\tsess1\t100.0\n"
        "PLAYER\t2\tFord 2-1\n"
        "BRIEF\tStrike the dump\n"
        "BULLSEYE\t0.0\t18520.0\n"
        "WAYPOINT\tWP1\t18520.0\t3000.0\t0.0\n"
        "WAYPOINT\tIP\t0.0\t6000.0\t37040.0\n"
        "WAYPOINT\tST\t-18520.0\t100.0\t18520.0\n"
        "CONTACT\tMig1\tMiG-29A\t1\t18520.0\t5000.0\t0.0\t0.0\t0.0\t0.0\n"
        "CONTACT\tTruck1\tUral-375\t1\t5000.0\t0.0\t0.0\t0.0\t0.0\t0.0\n"
        "AIRBASE\tCVN-74 Stennis\t2\t-9260.0\t0.0\t0.0\n"
        "EVENT\t1\t98.0\tMig1\tFord 2-1\tR-73\n"
    )
    snap = parse_tactical_tsv(raw)
    assert snap.player_name == "Ford 2-1"
    assert [w.name for w in snap.waypoints] == ["WP1", "IP", "ST"]
    assert is_ground_threat(snap.contacts[1]) is True
    assert is_ground_threat(snap.contacts[0]) is False

    v_ip = compute_vector(snap, "initial point", 0.0, 0.0, 60.0, 15000.0, 300.0)
    assert v_ip["found"] is True
    assert v_ip["label"] == "IP"
    assert v_ip["bearing_deg"] == 90
    assert v_ip["turn_dir"] == "right"
    assert v_ip["eta_min"] == 4.0

    v_wp = compute_vector(snap, "steerpoint 1", 0.0, 0.0, 20.0)
    assert v_wp["label"] == "WP1"
    assert v_wp["turn_dir"] == "left"

    v_st = compute_vector(snap, "surface target", 0.0, 0.0, 135.0)
    assert v_st["label"] == "ST"
    assert v_st["turn_dir"] == "on nose"

    assert compute_vector(snap, "bullseye", 0.0, 0.0, 90.0)["kind"] == "bullseye"
    v_b = compute_vector(snap, "bandit", 0.0, 0.0, 350.0, 10000.0)
    assert v_b["kind"] == "bandit"
    assert "MiG-29A" in str(v_b["label"])

    assert compute_vector(snap, "Stennis", 0.0, 0.0, 0.0)["label"] == "CVN-74 Stennis"
    assert compute_vector(snap, "home", 0.0, 0.0, 0.0)["found"] is True
    assert compute_vector(snap, "mars", 0.0, 0.0, 0.0)["found"] is False

    for bad in ("", "bad\theader\n", "1\ts1\tnan\n", "1\ts1\t10.0\nPLAYER\tbad\n"):
        with pytest.raises(InvalidInputError):
            parse_tactical_tsv(bad)


def test_find_player_shot_threats_and_dcs_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=1120.0,
        player_name="Player - F-14",
        contacts=(
            TacticalContact(name="SAM-SA2", type_name="SA-2", coalition=1, x=0.0, y=0.0, z=10000.0),
        ),
        events=(
            TacticalEvent(
                event_id=2,
                kind="HIT",
                model_time_s=1119.0,
                initiator="SAM-SA2",
                target="Player - F-14",
                weapon="",
            ),
            TacticalEvent(
                event_id=1,
                kind="SHOT",
                model_time_s=1050.0,
                initiator="SAM-SA2",
                target="Player - F-14",
                weapon="OLD",
            ),
            TacticalEvent(
                event_id=1,
                kind="SHOT",
                model_time_s=1118.0,
                initiator="Player - F-14",
                target="Player - F-14",
                weapon="SELF",
            ),
            TacticalEvent(
                event_id=1,
                kind="SHOT",
                model_time_s=1116.0,
                initiator="SAM-SA2",
                target="Player - F-14",
                weapon="SA2V755",
            ),
        ),
    )
    hit = find_player_shot_threats(snap, 0.0, 0.0, 0.0)
    assert hit["active"] is True
    assert hit["count"] == 1
    assert hit["latest_weapon"] == "SA2V755"
    assert hit["bearing_deg"] == 90.0

    snap2 = TacticalSnapshot(
        session="s1",
        model_time_s=50.0,
        player_name="",
        events=(
            TacticalEvent(
                event_id=1,
                kind="SHOT",
                model_time_s=48.0,
                initiator="MiG-29",
                target="Player-1",
                weapon="R-27",
            ),
        ),
    )
    hit2 = find_player_shot_threats(snap2, 0.0, 0.0, 0.0)
    assert hit2["active"] is True
    assert hit2["bearing_deg"] is None

    dcsctl_dir = tmp_path / "dcsctl"
    dcsctl_dir.mkdir()
    (dcsctl_dir / "tactical.tsv").write_text(
        "1\ts1\t100.0\n"
        "PLAYER\t2\tPlayer - F-14\n"
        "CONTACT\tSAM-1\tSA-2\t1\t0.0\t0.0\t10000.0\t0.0\t0.0\t0.0\n"
        "EVENT\t1\t98.0\tSAM-1\tPlayer - F-14\tSA2V755\n",
        encoding="utf-8",
    )
    status = {
        "aircraft": "F-14BU",
        "session": "s1",
        "model_time": "100.0",
        "flight.self.Position.x": "0.0",
        "flight.self.Position.z": "0.0",
        "flight.self.Heading": "0.0",
        "flight.altitude_agl_m": "1000.0",
        "flight.ias_mps": "180.0",
        "flight.mechanical.gear.value": "0.45",
    }
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: status)
    world_state.reset_world_engine()
    wsnap = world_state.get_world_engine().sample_dcs(tmp_path)
    assert wsnap is not None
    assert wsnap.threat.missile_launch is True
    assert wsnap.threat.bearing_deg == pytest.approx(90.0)
    assert any("MISSILE LAUNCH (SA2V755 from SAM-1)" in a for a in wsnap.cockpit_alerts)
    assert any("GEAR JAMMED/TRANSIT (45%)" in a for a in wsnap.cockpit_alerts)

    cms_state = auto_cms.read_dcs_state(str(tmp_path))
    assert cms_state is not None
    assert cms_state[1].missile_launch is True

    merged, alert = world_state.read_dcs_shot_threat(
        tmp_path, status, ThreatState(bearing_deg=180.0)
    )
    assert merged.bearing_deg == 180.0
    assert alert.startswith("MISSILE LAUNCH")
    (dcsctl_dir / "tactical.tsv").write_text(
        "1\ts1\t100.0\nPLAYER\t2\tPlayer - F-14\n", encoding="utf-8"
    )
    unchanged, empty_alert = world_state.read_dcs_shot_threat(tmp_path, status, ThreatState())
    assert unchanged.missile_launch is False
    assert empty_alert == ""


def test_f14_bios_lamps_and_read_dcs_bios_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mem = ExportMemory()
    mem.apply(_bios_pkt(ACFT_NAME[0], b"F-14BU".ljust(ACFT_NAME[1], b"\x00")), received_at=1.0)
    mem.apply(_bios_pkt(0x1000, (1).to_bytes(2, "little")), received_at=1.0)
    mem.apply(_bios_pkt(0x1002, (1).to_bytes(2, "little")), received_at=1.0)
    mem.apply(_bios_pkt(0x1004, (1).to_bytes(2, "little")), received_at=1.0)
    controls = tuple(
        BiosControl(
            identifier=cid,
            module="F-14B",
            category="Warnings",
            description=cid,
            control_type="led",
            outputs=(
                BiosOutput(type="integer", address=addr, mask=0xFFFF, shift_by=0, max_value=1),
            ),
            inputs=(),
        )
        for cid, addr in (
            ("PLT_MASTER_CAUTION", 0x1000),
            ("RIO_LAUNCH_LIGHT_1", 0x1002),
            ("PLT_MASTER_ARM_SW", 0x1004),
        )
    )
    cat = BiosCatalog(aircraft="F-14B", modules=("F-14B",), controls=controls, definition_hashes={})
    engine = world_state.WorldEngine()
    monkeypatch.setattr(engine, "_get_bios_catalog", lambda _p, ac: cat if ac == "F-14B" else None)
    fake_mirror = types.SimpleNamespace(peek=lambda _s, _ac: (mem, 5))
    monkeypatch.setattr(bios_mirror, "get_mirror", lambda: fake_mirror)

    alerts, threat = engine.read_dcs_cockpit_state(
        tmp_path, {"aircraft": "F-14BU", "session": "s1"}, ThreatState()
    )
    assert "MASTER CAUTION" in alerts
    assert "RWR MISSILE LAUNCH" in alerts
    assert "Master Arm OFF" in alerts
    assert threat.missile_launch is True

    mem.apply(_bios_pkt(0x1004, (0).to_bytes(2, "little")), received_at=2.0)
    alerts2, _ = engine.read_dcs_cockpit_state(
        tmp_path, {"aircraft": "F-14BU", "session": "s1"}, ThreatState()
    )
    assert "Master Arm ARM" in alerts2

    vals = engine.read_dcs_bios_values(tmp_path, "F-14BU", "s1", ("PLT_MASTER_ARM_SW", "MISSING"))
    assert vals == {"PLT_MASTER_ARM_SW": 0}
    assert engine.read_dcs_bios_values(tmp_path, "", "s1", ("X",)) == {}
    assert engine.read_dcs_bios_values(tmp_path, "UNKNOWN", "s1", ("X",)) == {}
    empty_mirror = types.SimpleNamespace(peek=lambda _s, _ac: (mem, 0))
    monkeypatch.setattr(bios_mirror, "get_mirror", lambda: empty_mirror)
    assert engine.read_dcs_bios_values(tmp_path, "F-14BU", "s1", ("PLT_MASTER_ARM_SW",)) == {}


def test_command_tree_core_and_adapter_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    branches = classify_command_branches("Master Arm Switch - ARM", "Weapons")
    assert "bvr_radar" in branches
    assert "bfm_guns" in branches
    assert "a2g_weapons" in branches
    assert classify_command_branches(" ", "") == ()
    assert resolve_branch_id("bvr_radar") == "bvr_radar"
    assert resolve_branch_id("dogfight") == "bfm_guns"
    assert resolve_branch_id("Carrier Launch") == "takeoff_deck"
    assert resolve_branch_id("   ") is None
    assert resolve_branch_id("nonexistent_branch") is None

    listed = list_command_branches(
        [("Master Arm - ARM", "Arm"), ("Landing Gear - DN", "Gear"), ("Chaff Dispense", "CMS")],
        phase="approach_landing",
    )
    assert listed[0].branch_id == "landing_recovery"

    objs = [
        types.SimpleNamespace(label="Master Arm - ARM", category="Weapons"),
        types.SimpleNamespace(label="Landing Gear - DN", category="Gear"),
    ]
    bid, hit = commands_in_branch(objs, "landing", limit=1)
    assert bid == "landing_recovery"
    assert len(hit) == 1
    assert commands_in_branch(objs, "bogus") == (None, [])

    res_list = dcs_tools.browse_command_tree(tmp_path, aircraft="F-16")
    assert res_list["aircraft"] == "F-16C_50"
    assert "branches" in res_list
    res_bad = dcs_tools.browse_command_tree(tmp_path, branch="nonsense", aircraft="F-16")
    assert res_bad["branch"] is None
    assert "error" in res_bad
    res_ok = dcs_tools.browse_command_tree(tmp_path, branch="bvr", aircraft="F-16", limit=5)
    assert res_ok["branch"] == "bvr_radar"

    monkeypatch.setattr(dcs_tools, "identity", lambda _p: (_ for _ in ()).throw(DcsctlError("off")))
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {
            "aircraft": "F-16C_50",
            "session": "bms-3d",
            "commands": [
                {"id": "sim:bms:SimTMSUp", "label": "TMS Up Radar Lock", "category": "Radar"}
            ],
        },
    )
    res_bms = dcs_tools.browse_command_tree(tmp_path, branch="radar")
    assert res_bms["session"] == "bms-3d"
    assert res_bms["total"] == 1
    monkeypatch.setattr(sim_registry, "list_active_sim_controls", lambda *_a, **_k: None)
    with pytest.raises(DcsctlError):
        dcs_tools.browse_command_tree(tmp_path, branch="radar")


def test_guided_coach_core_models_and_checks() -> None:
    sess = build_coach_session("FA-18C_hornet", "radar lock", "s1")
    assert sess is not None
    assert sess.procedure_id == "aa_lock"
    assert len(sess.steps) == 6
    assert build_coach_session("F-14BU", "catapult", "s1") is not None
    assert build_coach_session("UnknownJet", "aa_lock") is None
    assert build_coach_session("FA-18C_hornet", "unknown_xyz") is None

    s_ne = CoachStep(step_index=0, title="A", instruction="A", bios_field="F", bios_target="!=0")
    assert check_coach_step_done(s_ne, {"F": 2}) is True
    s_gu = CoachStep(step_index=0, title="A", instruction="A", flight_check="gear_up")
    assert check_coach_step_done(s_gu, {}, FlightContext(gear_down=False)) is True
    s_fl = CoachStep(step_index=0, title="A", instruction="A", flight_check="flaps_down")
    assert check_coach_step_done(s_fl, {}, FlightContext(flaps_down=True)) is True
    s_ab = CoachStep(step_index=0, title="A", instruction="A", flight_check="airborne")
    assert check_coach_step_done(s_ab, {}, FlightContext(airborne=True)) is True
    s_ot = CoachStep(step_index=0, title="A", instruction="A", flight_check="other")
    assert check_coach_step_done(s_ot, {}, FlightContext()) is False

    plain_step = CoachStep(step_index=0, title="Plain", instruction="Do it.")
    kb_step = CoachStep(step_index=1, title="KB", instruction="Press.", keybind="TMS Up")
    mini = CoachSession(
        procedure_id="p", title="Mini", aircraft="F-16C_50", steps=(plain_step, kb_step)
    )
    assert "Say next or skip." in format_coach_prompt(mini)
    mini2 = advance_coach_session(mini)
    assert "[keybind: TMS Up]" in format_coach_prompt(mini2)
    mini3 = advance_coach_session(mini2)
    assert mini3.completed is True
    assert format_coach_prompt(mini3) == "Checklist complete: Mini."


def test_guided_coach_controller_and_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    boxed_calls: list[str] = []
    cleared: list[int] = []

    def _fake_clear(_p: Path, hid: int) -> int:
        cleared.append(hid)
        return 1

    def _fake_box(_p: Path, _ac: str, q: str, **_k: Any) -> str:
        boxed_calls.append(q)
        return f"PNT_{len(boxed_calls)}"

    monkeypatch.setattr(highlight, "clear_highlight", _fake_clear)
    monkeypatch.setattr(highlight, "auto_box_control", _fake_box)
    bios_state: dict[str, int] = {"MASTER_MODE_AA_LT": 0, "MASTER_ARM_SW": 0}
    monkeypatch.setattr(
        world_state.get_world_engine(),
        "read_dcs_bios_values",
        lambda _p, _ac, _s, fields: {f: bios_state[f] for f in fields if f in bios_state},
    )
    world_state.reset_coach_controller()
    ctrl = world_state.get_coach_controller()
    assert ctrl.status() == "No active guided coaching checklist."
    assert ctrl.advance(tmp_path) == "No active guided coaching checklist."
    assert ctrl.poll_progress(tmp_path, FlightContext(session="s1")) == ""

    start_msg = ctrl.start(tmp_path, "FA-18C_hornet", "aa_lock", "s1")
    assert "Step 1/6" in start_msg
    assert "PNT_1" in start_msg
    assert ctrl.active() is not None
    assert "Step 1/6" in ctrl.status()
    assert ctrl.poll_progress(tmp_path, FlightContext(session="s1")) == ""

    bios_state["MASTER_MODE_AA_LT"] = 1
    note = ctrl.poll_progress(tmp_path, FlightContext(session="s1"))
    assert "Confirmed Master Mode A/A" in note
    assert "Step 2/6" in note
    assert "PNT_2" in note
    assert ctrl.pop_notification() == note
    assert ctrl.pop_notification() == ""

    assert "Step 3/6" in ctrl.advance(tmp_path)
    assert "Step 4/6" in ctrl.advance(tmp_path)
    assert "Step 5/6" in ctrl.advance(tmp_path)
    assert "Step 6/6" in ctrl.advance(tmp_path)
    assert "Checklist complete" in ctrl.advance(tmp_path)
    assert ctrl.active() is None

    assert "No guided clickable checklist" in ctrl.start(tmp_path, "UnknownJet", "aa_lock", "s1")
    ctrl.start(tmp_path, "FA-18C_hornet", "case1_landing", "s1")
    assert ctrl.poll_progress(tmp_path, FlightContext(session="s2")) == ""
    assert ctrl.active() is None

    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {"aircraft": "F-16C_50", "session": "s9"},
    )
    assert "Step 1/3" in world_state.handle_coach_tool(
        tmp_path, {"action": "start", "procedure": "landing"}
    )
    assert "Step 2/3" in world_state.handle_coach_tool(tmp_path, {"action": "skip"})
    assert "Step 2/3" in world_state.handle_coach_tool(tmp_path, {"action": "status"})
    assert "cancelled" in world_state.handle_coach_tool(tmp_path, {"action": "cancel"}).lower()
    with pytest.raises(ValueError, match="requires a procedure"):
        world_state.handle_coach_tool(tmp_path, {"action": "start"})
    with pytest.raises(ValueError, match="must be start"):
        world_state.handle_coach_tool(tmp_path, {"action": "bogus"})
    world_state.reset_coach_controller()


def test_get_vector_adapter_and_sim_assistant_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        waypoints=(TacticalWaypoint(name="IP", x=0.0, y=3000.0, z=18520.0),),
    )
    monkeypatch.setattr(tactical, "fetch_tactical_snapshot", lambda _p: snap)
    monkeypatch.setattr(
        flight_observation,
        "snapshot",
        lambda _p: {
            "fields": {
                "self.Position.x": 0.0,
                "self.Position.z": 0.0,
                "self.Heading": 0.0,
                "altitude_msl_m": 3000.0,
                "ias_mps": 150.0,
            }
        },
    )
    res = dcs_tools.get_vector(tmp_path, "IP")
    assert res["found"] is True
    assert res["sim"] == "dcs"
    assert res["bearing_deg"] == 90
    assert res["waypoints"] == ["IP"]

    assert sim_assistant.call(tmp_path, "get_vector", {"target": "IP"})["found"] is True
    with pytest.raises(ValueError, match="target"):
        sim_assistant.call(tmp_path, "get_vector", {"target": 123})
    with pytest.raises(ValueError, match="browse_command_tree"):
        sim_assistant.call(tmp_path, "browse_command_tree", {"limit": True})

    monkeypatch.setattr(
        tactical,
        "fetch_tactical_snapshot",
        lambda _p: (_ for _ in ()).throw(DcsctlError("off")),
    )
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda _s: types.SimpleNamespace(active_vector=lambda _t: {"found": False}),
    )
    with pytest.raises(DcsctlError):
        dcs_tools.get_vector(tmp_path, "IP")

    store = ChatStore(tmp_path)
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a, **_k: 1)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "")
    msg, extra = sim_assistant._ops_tool(
        store,
        store.settings(),
        "coach_procedure",
        {
            "action": "start",
            "procedure": "aa_lock",
            "coach_mode": "coach",
            "aircraft": "FA-18C_hornet",
        },
        threading.Event(),
        "c1",
        "can you coach me through radar lock?",
    )
    assert msg is not None
    assert "Step 1/6" in msg
    assert extra == {}
    msg2, extra2 = sim_assistant._ops_tool(
        store,
        store.settings(),
        "coach_procedure",
        {"action": "cancel", "more_steps": True},
        threading.Event(),
    )
    assert msg2 is None
    assert extra2 is not None
    assert "cancelled" in extra2["executed"].lower()


def test_batch5_ranking_flight_phase_flaps_and_asr() -> None:
    tool_ns = types.SimpleNamespace
    r1 = dcs_tools.rank_commands(
        [
            tool_ns(label="Canopy Control Switch", category="Cockpit", interface="bind"),
            tool_ns(label="Landing Gear - UP", category="Gear", interface="bind"),
        ],
        "can you raise gear",
    )
    assert r1[0].label == "Landing Gear - UP"

    r2 = dcs_tools.rank_commands(
        [
            tool_ns(label="Right Tank Jettison", category="Stores", interface="bind"),
            tool_ns(label="Right Engine Cutoff", category="Engine", interface="bind"),
            tool_ns(label="Heading Bug", category="Nav", interface="bind"),
        ],
        "am I on the right track for heading",
    )
    assert r2[0].label == "Heading Bug"

    r3 = dcs_tools.rank_commands(
        [
            tool_ns(label="Radar Break Lock", category="Radar", interface="bind"),
            tool_ns(label="Wheel Brake", category="Flight Control", interface="bind"),
        ],
        "hit the break",
    )
    assert r3[0].label == "Wheel Brake"

    r4 = dcs_tools.rank_commands(
        [
            tool_ns(
                label="Gun Trigger - SECOND DETENT (Press to shoot)",
                category="Stick",
                interface="bind",
            ),
            tool_ns(label="Master Arm Switch - SAFE", category="Arm", interface="bind"),
            tool_ns(label="Master Arm Switch, ARM/SAFE", category="Arm", interface="set_state"),
        ],
        "master arm",
    )
    assert r4[0].interface == "set_state"

    sam = classify_flight_phase(
        FlightContext(
            aircraft="F-14BU", session="s1", airborne=True, altitude_agl_ft=8000.0, ias_kt=350.0
        ),
        ThreatState(),
        tactical_summary="No airborne hostiles. SAM/Ground (AVOID): p-19 BRA 115 for 40.0 NM.",
    )
    assert sam.phase == "cruise_nav"
    assert sam.bandit_bvr is False
    wvr = classify_flight_phase(
        FlightContext(
            aircraft="F-15C", session="s1", airborne=True, altitude_agl_ft=9000.0, ias_kt=380.0
        ),
        ThreatState(),
        tactical_summary="Alpha (Su-27): 6 o'clock, 2.8 NM, 8668 ft.",
    )
    assert wvr.phase == "wvr_dogfight"
    assert wvr.bandit_wvr is True

    assert parse_dcs_flight_state({"flight.mechanical.flaps.value": "0.14"}).flaps_down is False
    assert parse_dcs_flight_state({"flight.mechanical.flaps.value": "0.20"}).flaps_down is True

    assert (
        clean_transcript("shotless on the board near tanis") == "shotless on the board near tanis"
    )
    assert (
        clean_transcript("second make in fireball with gunfallen")
        == "second make in fireball with gunfallen"
    )
    assert (
        clean_transcript("window I turn to year point with nightfishing")
        == "window I turn to year point with nightfishing"
    )
    assert (
        clean_transcript("tri emergency gear auto arc label's gone")
        == "tri emergency gear auto arc label's gone"
    )


def test_batch5_bms_fixes_rwr_vector_and_awacs_macro(tmp_path: Path) -> None:
    fd = BmsFlightData(
        z=-20056.0,
        kias=350.0,
        currentHeading=90.0,
        distanceToBeacon=24.5,
        bearingToBeacon=366.0,
        RwrObjectCount=4,
    )
    fd.RWRsymbol[0], fd.bearing[0] = 98, math.radians(180.0)
    fd.RWRsymbol[1], fd.bearing[1], fd.missileActivity[1] = 46, math.radians(90.0), 1
    fd.RWRsymbol[2], fd.bearing[2], fd.missileLaunch[2] = 77, math.radians(270.0), 1
    fd.RWRsymbol[3], fd.bearing[3] = 0, math.radians(0.0)
    fd2 = BmsFlightData2(navMode=2, powerBits=0x3F, pilotsOnline=1, miscBits=0)
    iv = BmsIntellivibeData(In3D=True, IsPaused=False, IsFrozen=False)

    ctx, _ = parse_shared_memory_bytes(bytes(fd), bytes(fd2), bytes(iv))
    assert "FCR OFF" not in ctx.cockpit_notes
    assert "HSI NAV" in ctx.cockpit_notes
    assert "ALT 20056 ft MSL" in ctx.cockpit_notes
    assert "STPT brg 006 24.5 NM" in ctx.cockpit_notes

    pic = format_rwr_picture(fd, 90.0)
    assert "EWR/Search (SEARCH)" in pic
    assert "MiG-29/Fighter (LOCK)" in pic
    assert "Radar #77 (LAUNCH)" in pic
    assert "Emitter 4 (SEARCH)" in pic

    sent: list[list[tuple[int, bool, bool]]] = []
    mem_map: dict[str, bytes] = {
        "FalconSharedMemoryArea": bytes(fd),
        "FalconSharedMemoryArea2": bytes(fd2),
        "FalconIntellivibeSharedMemoryArea": bytes(iv),
    }
    plug = BmsSimPlugin(
        install_dir=tmp_path,
        reader=lambda n, _sz: mem_map.get(n),
        sender=lambda evs: sent.append(list(evs)),
    )
    v_stpt = plug.active_vector("steerpoint")
    assert v_stpt["found"] is True
    assert v_stpt["bearing_deg"] == 6
    assert v_stpt["eta_min"] is not None
    v_rwr = plug.active_vector("nearest bandit")
    assert v_rwr["found"] is True
    assert v_rwr["kind"] == "rwr"
    assert v_rwr["bearing_deg"] == 270

    fd_empty = BmsFlightData(z=-50.0, kias=0.0, distanceToBeacon=0.0, RwrObjectCount=0)
    mem_map["FalconSharedMemoryArea"] = bytes(fd_empty)
    assert plug.active_vector("bandit")["found"] is False
    mem_map.clear()
    assert plug.active_vector("stpt")["found"] is False

    mem_map["FalconSharedMemoryArea"] = bytes(fd)
    mem_map["FalconSharedMemoryArea2"] = bytes(fd2)
    mem_map["FalconIntellivibeSharedMemoryArea"] = bytes(iv)
    plug._bindings_cache = {}
    assert "Q -> 2" in plug.awacs_macro("bogey_dope")
    assert "Q -> 1" in plug.awacs_macro("picture")
    plug._bindings_cache = {
        "RadioAWACSCommand": BmsKeyBinding(callback="RadioAWACSCommand", dik=0x10, combo_label="Q"),
        "AWACSRequestPicture": BmsKeyBinding(
            callback="AWACSRequestPicture", dik=0x19, combo_label="P"
        ),
    }
    assert "Q -> 2" in plug.awacs_macro("bogey_dope")
    assert "AWACSRequestPicture" in plug.awacs_macro("picture")
    assert len(sent) == 4

    fd2_ralt = BmsFlightData2(miscBits=MISCBIT_RALT_VALID, RALT=-500.0, pilotsOnline=1)
    ctx_r, _ = parse_shared_memory_bytes(bytes(fd), bytes(fd2_ralt), bytes(iv))
    assert not any(n.startswith("ALT ") for n in ctx_r.cockpit_notes)
    fd_low = BmsFlightData(z=-20.0, lightBits2=LIGHTBIT2_LAUNCH)
    ctx_l, _ = parse_shared_memory_bytes(bytes(fd_low), bytes(fd2), bytes(iv))
    assert not any(n.startswith("ALT ") for n in ctx_l.cockpit_notes)


def test_hud_overlay_multi_row_colors(monkeypatch: pytest.MonkeyPatch) -> None:
    assert hud_overlay.classify_hud_role("thinking", "YOU", "hello") == "pilot"
    assert hud_overlay.classify_hud_role("ok", "JOKER · CMD", "Executed") == "cmd"
    assert hud_overlay.classify_hud_role("ok", "JOKER · COACH", "Step 1") == "cmd"
    assert hud_overlay.classify_hud_role("warn", "JOKER · CMS", "Launch") == "alert"
    assert hud_overlay.classify_hud_role("warn", "JOKER", "Warn") == "alert"
    assert hud_overlay.classify_hud_role("listening", "JOKER · MIC", "...") == "info"
    assert hud_overlay.classify_hud_role("ok", "JOKER", "Heading 090.") == "joker"

    fake_root = MagicMock()
    monkeypatch.setattr(tk, "StringVar", lambda **_k: MagicMock())
    monkeypatch.setattr(tk, "Toplevel", lambda _r: MagicMock(winfo_screenwidth=lambda: 1920))
    monkeypatch.setattr(ttk, "Frame", lambda *_a, **_k: MagicMock())
    mapped_flags: list[bool] = []

    def _make_lbl(*_a: Any, **_k: Any) -> MagicMock:
        lbl = MagicMock()
        lbl.winfo_ismapped.side_effect = lambda: bool(mapped_flags)
        return lbl

    monkeypatch.setattr(ttk, "Label", _make_lbl)
    ov = hud_overlay.HudOverlay(fake_root, enabled=True)
    # Persistent multi-row mode (ttl >= 120): caps at 6 rows.
    ov.show_banner("thinking", "YOU", "First", ttl_s=120)
    mapped_flags.append(True)
    ov.show_banner("ok", "JOKER · CMD", "Second", ttl_s=120)
    for i in range(6):
        ov.show_banner("ok", "JOKER", f"Line {i}", ttl_s=120)
    assert len(ov._history) == 6
    # Non-persistent single-row mode hides stacked rows and shows body label.
    ov.show_banner("ok", "JOKER", "Transient", ttl_s=15)
    mapped_flags.clear()
    ov.show_banner("ok", "JOKER", "Transient 2", ttl_s=15)
    ov.show_banner("ok", "JOKER", "", ttl_s=0)
    assert ov._history == []
    ov.destroy()


def test_chat_ui_reply_titles_and_coach_poll_notification(tmp_path: Path) -> None:
    assert chat_ui._reply_hud_title("Step 1/4 (Master Arm)") == "JOKER · COACH"
    assert chat_ui._reply_hud_title("Executed Master Arm ARM.") == "JOKER · CMD"
    assert chat_ui._reply_hud_title("Unavailable: offline") == "JOKER · ALERT"
    assert chat_ui._reply_hud_title("Bandit is 090 for 12 NM.") == "JOKER"

    win = object.__new__(chat_ui.ChatWindow)
    win.store = ChatStore(tmp_path)
    win.aircraft_status = MagicMock()
    win.jobs = []
    win._last_sim_session = "s1"
    win.stop = threading.Event()
    win._next_world_sample_at = float("inf")
    win.hud_overlay = MagicMock()
    win.mailbox = None
    win.speech = MagicMock()
    win.tts_pool = MagicMock()
    win.tts_job = None
    win._tts_was_speaking = False
    published: list[tuple[str, str, str]] = []
    spoken: list[str] = []
    win._publish_hud = lambda tone, title, body, **_k: published.append((tone, title, body))  # type: ignore[method-assign]
    win._speak = lambda txt, **_k: spoken.append(txt)  # type: ignore[method-assign]
    win._sync_overlay_visibility = lambda: None  # type: ignore[method-assign]
    fut: Future[tuple[world_state.WorldSnapshot | None, str]] = Future()
    snap = world_state.WorldSnapshot(sim="dcs", aircraft="FA-18C_hornet", session="s1")
    fut.set_result((snap, "FA-18C"))
    win.world_job = fut
    ctrl = world_state.get_coach_controller()
    ctrl._pending_notice = "Confirmed Master Mode A/A. Step 2/4."
    win._poll_world(win.store.settings())
    assert published == [("ok", "JOKER · COACH", "Confirmed Master Mode A/A. Step 2/4.")]
    assert spoken == ["Confirmed Master Mode A/A. Step 2/4."]

    # Also cover voice_tts_enabled=False on coach_note and background _sample coach polling.
    win.store.save_settings(
        win.store.settings().model_copy(
            update={"voice_tts_enabled": False, "dcs_dir": str(tmp_path)}
        )
    )
    fut2: Future[tuple[world_state.WorldSnapshot | None, str]] = Future()
    fut2.set_result((snap, "FA-18C"))
    win.world_job = fut2
    ctrl._pending_notice = "Confirmed Step 2."
    win._next_world_sample_at = 0.0
    submitted: list[tuple[Any, Any]] = []

    def _fake_submit(fn: Any, arg: Any) -> MagicMock:
        submitted.append((fn, arg))
        return MagicMock()

    win.assist_pool = types.SimpleNamespace(submit=_fake_submit)  # type: ignore[assignment]
    win._poll_world(win.store.settings())
    assert len(spoken) == 1
    assert len(submitted) == 1
    fn, arg = submitted[0]
    world_state.get_world_engine().sample_active = lambda *_a, **_k: snap  # type: ignore[method-assign]
    fn(arg)
    world_state.reset_coach_controller()
    world_state.reset_world_engine()


def test_batch5_coverage_edge_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # guided_coach >= and > operators.
    assert check_coach_step_done(
        CoachStep(step_index=0, title="D", instruction="D", bios_field="X", bios_target=">=1"),
        {"X": 2},
    )
    assert check_coach_step_done(
        CoachStep(step_index=0, title="H", instruction="H", bios_field="X", bios_target=">0"),
        {"X": 5},
    )
    # command_tree non-matching item branch.
    bid, hits = commands_in_branch(
        [
            {"label": "Radio Volume", "category": "Audio"},
            {"label": "Landing Gear", "category": "Gear"},
        ],
        "landing",
    )
    assert bid == "landing_recovery"
    assert len(hits) == 1
    # tactical: bandit target with empty contacts; shot threat with non-matching contact.
    empty_snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        player_name="Player",
        contacts=(
            TacticalContact(name="Other", type_name="Su-27", coalition=2, x=1.0, y=0.0, z=1.0),
        ),
        events=(
            TacticalEvent(
                event_id=1,
                kind="SHOT",
                model_time_s=9.0,
                initiator="SAM",
                target="Player",
                weapon="SA2",
            ),
        ),
    )
    assert compute_vector(empty_snap, "bandit", 0.0, 0.0, 0.0)["found"] is False
    assert find_player_shot_threats(empty_snap, 0.0, 0.0, 0.0)["bearing_deg"] is None
    # dcs_tools: browse_command_tree live path; get_vector BMS branches; sim_assistant.call.
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-16C_50", "session": "s1"})
    assert dcs_tools.browse_command_tree(tmp_path)["aircraft"] == "F-16C_50"
    assert "branches" in sim_assistant.call(tmp_path, "browse_command_tree", {"aircraft": "F-16"})
    monkeypatch.setattr(
        tactical, "fetch_tactical_snapshot", lambda _p: (_ for _ in ()).throw(DcsctlError("off"))
    )
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda _s: types.SimpleNamespace(
            active_vector=lambda _t: {"found": True, "bearing_deg": 45}
        ),
    )
    assert dcs_tools.get_vector(tmp_path, "stpt")["sim"] == "bms"
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: None)
    with pytest.raises(DcsctlError):
        dcs_tools.get_vector(tmp_path, "stpt")
    # world_state: F-14 catalog without PLT_MASTER_ARM_SW; sample_dcs with gear=0.0 (not jammed).
    empty_cat = BiosCatalog(aircraft="F-14B", modules=("F-14B",), controls=(), definition_hashes={})
    alerts, _ = world_state._extract_f14_cockpit(empty_cat, ExportMemory(), ThreatState())
    assert alerts == []
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a, **_k: {
            "aircraft": "F-15C",
            "session": "s1",
            "flight.mechanical.gear.value": "0.0",
        },
    )
    ws = world_state.WorldEngine().sample_dcs(tmp_path)
    assert ws is not None
    assert not any("JAMMED" in a for a in ws.cockpit_alerts)
