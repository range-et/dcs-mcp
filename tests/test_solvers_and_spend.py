# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for 4-tier token spend, local offload, and unified sim-invariant solvers."""

from __future__ import annotations

import threading
import time
import types
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import (
    auto_cms,
    chat_backend,
    dcs_runtime,
    dcs_tools,
    flight_engineer,
    mcp_server,
    sim_assistant,
    sim_registry,
    slash_commands,
    solver_runner,
    tactical,
    trace_store,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.assists import FlightContext, ThreatState
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.routing_gate import (
    RouteContext,
    build_local_prompt,
    decide_route,
    match_local_shortcut,
)
from dcsctl.core.solvers import (
    FlightControlCommand,
    Kinematics3D,
    PidState,
    RadarGridState,
    WaypointTarget,
    step_auto_dodge,
    step_radar_grid_search,
    step_waypoint_pid,
)
from dcsctl.core.tactical import TacticalContact, TacticalSnapshot


def test_four_tier_spend_telemetry_and_legacy_migration(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    with store.connect() as db:
        db.execute(
            "CREATE TABLE llm_usage(seq INTEGER PRIMARY KEY, provider TEXT, model TEXT, "
            "prompt_tokens INTEGER, completion_tokens INTEGER, cost_usd REAL, created REAL)"
        )
        db.execute(
            "INSERT INTO llm_usage VALUES(1, 'openrouter', 'anthropic/claude-sonnet-4.6', "
            "4000, 200, 0.025, 1.0)"
        )
    assert trace_store.classify_llm_tier("zero_llm", "slash") == "zero_llm"
    assert trace_store.classify_llm_tier("lfm", "lfm") == "local_lfm"
    assert trace_store.classify_llm_tier("openrouter", "openai/gpt-4.1-mini") == "cloud_mini"
    assert trace_store.classify_llm_tier("openrouter", "anthropic/claude-sonnet-4.6") == "frontier"

    trace_store.record_llm_usage(
        store, "zero_llm", "auto_cms", None, route_reason="cms", aircraft="FA-18C_hornet"
    )
    trace_store.record_llm_usage(
        store,
        "lfm",
        "lfm",
        {"prompt_tokens": 350, "completion_tokens": 25},
        route_reason="checklist_shortcut",
        local_mode="checklist",
        utterance="lock the next target",
    )
    trace_store.record_llm_usage(
        store,
        "openrouter",
        "openai/gpt-4.1-mini",
        {"prompt_tokens": 3200, "completion_tokens": 80, "cost": 0.002},
        route_reason="ops_or_tactical",
        utterance="Check my stores and suggest tactic",
        escalated=True,
    )
    summary = trace_store.usage_summary(store)
    assert summary["zero_llm_calls"] == 1
    assert summary["lfm_calls"] == 1
    assert summary["cloud_mini_calls"] == 1
    assert summary["frontier_calls"] == 1
    assert summary["total_calls"] == 3
    assert summary["offload_pct"] == 33.3
    assert "zero-LLM" in summary["summary"]
    assert len(summary["top_cloud_intents"]) == 2

    assert trace_store.format_spend_report(ChatStore(tmp_path / "empty")).startswith("LLM spend:")
    report = trace_store.format_spend_report(store)
    assert "Zero-LLM fast-path:" in report
    assert "Top cloud-leaking intents" in report

    cid = store.new_chat()
    slash_out = slash_commands.reply(store, cid, "/spend", threading.Event())
    assert slash_out is not None
    assert "Frontier:" in slash_out

    chat_backend.respond(store, cid, "/cancel", threading.Event())
    assert trace_store.usage_summary(store)["zero_llm_calls"] == 2

    srv = mcp_server.create_server(store)
    tool_fn = srv._tool_manager._tools["spend_report"].fn
    assert tool_fn()["frontier_calls"] == 1


def test_local_checklist_and_vector_routing_offload() -> None:
    assert match_local_shortcut("") == ("", "")
    assert match_local_shortcut("where is the closest bandit?") == ("vector", "bandit")
    assert match_local_shortcut("vector me to home base") == ("vector", "home")
    assert match_local_shortcut("heading to carrier") == ("vector", "carrier")
    assert match_local_shortcut("bearing to bullseye") == ("vector", "bullseye")
    assert match_local_shortcut("vector to IP") == ("vector", "ip")
    assert match_local_shortcut("walk me through carrier launch") == (
        "checklist",
        "start|carrier_launch|coach",
    )
    assert match_local_shortcut("lock the next target") == (
        "checklist",
        "start|lock_next_target|auto",
    )
    assert match_local_shortcut("lock him up") == ("checklist", "start|aa_lock|auto")
    assert match_local_shortcut("lock him up", no_aa_radar=True) == ("", "")
    assert match_local_shortcut("next step") == ("checklist", "next||coach")
    assert match_local_shortcut("skip step") == ("checklist", "skip||coach")
    assert match_local_shortcut("cancel coach") == ("checklist", "cancel||coach")
    assert match_local_shortcut("do the checklist") == ("checklist", "do_it||auto")
    assert match_local_shortcut("prep for landing") == ("checklist", "start|case1_landing|auto")
    assert match_local_shortcut("dogfight setup") == ("checklist", "start|bfm_dogfight|auto")
    assert match_local_shortcut("cold start") == ("checklist", "start|cold_start|auto")
    assert match_local_shortcut("a2g setup") == ("checklist", "start|a2g_strike|auto")

    ctx = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Gear Down [Gear]",))
    d_chk = decide_route("lock the next target", True, True, ctx)
    assert d_chk.target == "local"
    assert d_chk.local_mode == "checklist"
    assert d_chk.allowed_tools == ("coach_procedure", "escalate")
    p_chk = build_local_prompt(d_chk, ctx)
    assert "lock_next_target" in p_chk
    assert "FA-18C_hornet" in p_chk
    assert "Aircraft:" not in build_local_prompt(d_chk, RouteContext())

    d_vec = decide_route("where is the closest bandit?", True, True, ctx)
    assert d_vec.target == "local"
    assert d_vec.local_mode == "vector"
    assert d_vec.allowed_tools == ("get_vector", "escalate")
    p_vec = build_local_prompt(d_vec, ctx)
    assert "Suggested target: bandit" in p_vec
    assert "Aircraft:" not in build_local_prompt(d_vec, RouteContext())

    assert decide_route("don't lock the next target", True, True, ctx).target == "cloud"
    p51 = RouteContext(aircraft="P-51D", no_aa_radar=True)
    assert decide_route("lock him up", True, True, p51).reason == "non_radar_safety"


def test_sim_invariant_solvers_pid_dodge_and_radar_grid() -> None:
    kin = Kinematics3D(
        x_m=0.0,
        z_m=0.0,
        altitude_msl_ft=5000.0,
        altitude_agl_ft=4000.0,
        heading_deg=0.0,
        pitch_deg=0.0,
        bank_deg=0.0,
        ias_kt=450.0,
        airborne=True,
    )
    tgt = WaypointTarget(
        label="B1",
        x_m=18520.0,
        z_m=18520.0,
        altitude_ft=12000.0,
        target_ias_kt=350.0,
        vx_mps=150.0,
        vz_mps=50.0,
        mode="intercept",
    )
    cmd, st = step_waypoint_pid(kin, tgt, PidState(), dt_s=0.5)
    assert cmd.roll_cmd > 0
    assert cmd.pitch_cmd > 0
    assert cmd.airbrake is True
    assert cmd.reason == "track_B1"

    stall_cmd, _ = step_waypoint_pid(
        kin.model_copy(update={"ias_kt": 140.0, "aoa_deg": 18.0}), tgt, st
    )
    assert stall_cmd.reason == "stall_guard"
    assert stall_cmd.throttle_cmd == 1.0

    gcas_cmd, _ = step_waypoint_pid(
        kin.model_copy(update={"altitude_agl_ft": 350.0}),
        tgt.model_copy(update={"altitude_ft": 100.0, "mode": "navigate"}),
        st,
    )
    assert gcas_cmd.reason == "gcas_pullup"
    assert gcas_cmd.desired_pitch_deg >= 8.0

    arr_cmd, _ = step_waypoint_pid(
        kin.model_copy(update={"x_m": 0.0, "z_m": 0.0, "altitude_msl_ft": 5000.0}),
        WaypointTarget(x_m=0.0, z_m=0.0, altitude_ft=5000.0, mode="navigate"),
        st,
    )
    assert arr_cmd.arrived is True
    assert arr_cmd.reason == "arrived"

    none_cmd, _, st0 = step_auto_dodge(
        FlightContext(airborne=True), kin, ThreatState(missile_launch=False), PidState()
    )
    assert none_cmd is None
    assert not st0.dodge_active

    d_rad, cms_r, st1 = step_auto_dodge(
        FlightContext(airborne=True, heading_deg=0.0),
        kin.model_copy(update={"bank_deg": 45.0}),
        ThreatState(missile_launch=True, radar_lock=True, bearing_deg=30.0),
        st0,
    )
    assert d_rad is not None
    assert d_rad.reason == "auto_dodge_radar_notch"
    assert cms_r.action in ("chaff", "both")
    assert st1.dodge_active

    d_ir, cms_i, _ = step_auto_dodge(
        FlightContext(airborne=True, heading_deg=180.0),
        kin.model_copy(update={"heading_deg": 180.0, "altitude_agl_ft": 800.0}),
        ThreatState(missile_launch=True, ir_threat=True, bearing_deg=90.0, bearing_frame="compass"),
        st1,
        now_s=20.0,
    )
    assert d_ir is not None
    assert d_ir.reason == "auto_dodge_ir_break"
    assert d_ir.desired_pitch_deg > 0
    assert d_ir.throttle_cmd < 0.5
    assert cms_i.action == "flare"

    d_none_brg, _, _ = step_auto_dodge(
        FlightContext(airborne=True),
        kin,
        ThreatState(missile_launch=True, bearing_deg=None),
        st1,
        now_s=30.0,
    )
    assert d_none_brg is not None


def test_sim_invariant_radar_grid_search_paths() -> None:
    a_nr, s_nr = step_radar_grid_search({}, RadarGridState(), locked=False, has_aa_radar=False)
    assert a_nr["action"] == "no_radar"
    assert s_nr.exhausted
    a_lk, s_lk = step_radar_grid_search({}, RadarGridState(), locked=True)
    assert a_lk["action"] == "locked"
    assert s_lk.locked
    a_sw, _ = step_radar_grid_search({"count": 0}, RadarGridState(), locked=False)
    assert a_sw["action"] == "search_sweep"
    a_gm, _ = step_radar_grid_search(
        {"count": 1, "need_turn": "Outside gimbal", "active": {"bearing_deg": 120.0}},
        RadarGridState(),
        locked=False,
    )
    assert a_gm["action"] == "turn_to_gimbal"
    assert a_gm["desired_heading_deg"] == 120.0

    plan_acm = {"count": 1, "recommended_mode": "ACM", "recommended_range_nm": 10, "elev_pulses": 0}
    gs = RadarGridState()
    seen_cells: list[str] = []
    for _ in range(12):
        act, gs = step_radar_grid_search(plan_acm, gs, locked=False)
        if act["action"] == "exhausted":
            break
        seen_cells.append(str(act["cell"]))
    assert gs.exhausted
    assert len(seen_cells) == 10
    plan_rws = {"count": 1, "recommended_mode": "RWS", "recommended_range_nm": 40, "elev_pulses": 0}
    a_rws, _ = step_radar_grid_search(plan_rws, RadarGridState(), locked=False)
    assert a_rws["cell"] == "RWS:40:0"


def test_solver_runner_dcs_kinematics_axes_and_waypoint_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = FlightContext(airborne=True, ias_kt=300.0, heading_deg=90.0, altitude_agl_ft=2000.0)
    kin_full = solver_runner.extract_dcs_kinematics(
        {
            "flight.self.Position.x": "100.0",
            "flight.self.Position.z": "bad",
            "flight.altitude_msl_m": "1000.0",
            "flight.altitude_agl_m": "500.0",
            "flight.self.Heading": "1.570796",
            "flight.self.Pitch": "0.1",
            "flight.self.Bank": "-0.2",
            "flight.ias_mps": "150.0",
            "flight.vertical_speed_mps": "5.0",
            "flight.aoa_raw": "0.1",
        },
        ctx,
    )
    assert kin_full.x_m == 100.0
    assert kin_full.z_m == 0.0
    assert kin_full.heading_deg == pytest.approx(90.0, abs=0.2)
    assert solver_runner.extract_dcs_kinematics({}, FlightContext(airborne=True)).ias_kt == 250.0
    assert solver_runner.extract_context_kinematics(ctx).heading_deg == 90.0
    assert solver_runner._opt_float({"k": "nan"}, "k") is None

    ax_tools = [
        types.SimpleNamespace(interface="axis", label="Roll", identifier="ax_r", unavailable=""),
        types.SimpleNamespace(
            interface="axis", label="Stick Pitch", identifier="ax_p", unavailable=""
        ),
        types.SimpleNamespace(
            interface="axis", label="Throttle Both", identifier="ax_t", unavailable=""
        ),
        types.SimpleNamespace(interface="bind", label="Gear", identifier="g1", unavailable=""),
    ]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: ax_tools)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: str(t.identifier))
    axes = solver_runner.resolve_dcs_axes(tmp_path, "FA-18C_hornet")
    assert axes == solver_runner.DcsAxisMap(roll_id="ax_r", pitch_id="ax_p", throttle_id="ax_t")

    sent: list[tuple[str, Any]] = []

    def _rec_exec(_s: Any, cid: str, val: Any, *_a: Any) -> str:
        sent.append((cid, val))
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _rec_exec)
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    stop = threading.Event()
    out = solver_runner.apply_dcs_control_command(
        settings,
        "FA-18C_hornet",
        "s1",
        axes,
        FlightControlCommand(roll_cmd=0.2, pitch_cmd=0.1, throttle_cmd=1.0),
        stop=stop,
    )
    assert len(out) == 3
    assert sent[-1] == ("ax_t", -1.0)
    solver_runner.neutral_dcs_stick(settings, "FA-18C_hornet", "s1", axes, stop)
    assert (
        solver_runner.apply_dcs_control_command(
            settings,
            "FA-18C_hornet",
            "s1",
            solver_runner.DcsAxisMap(),
            FlightControlCommand(),
            stop=stop,
        )
        == []
    )
    solver_runner.neutral_dcs_stick(
        settings, "FA-18C_hornet", "s1", solver_runner.DcsAxisMap(), stop
    )

    monkeypatch.setattr(time, "sleep", lambda _s: None)
    ticks_state = iter(
        [
            {
                "aircraft": "FA-18C_hornet",
                "session": "s1",
                "flight.altitude_agl_m": "1000",
                "flight.altitude_msl_m": "1000",
                "flight.self.Position.x": "0",
                "flight.self.Position.z": "0",
                "flight.self.Heading": "0",
                "flight.ias_mps": "150",
                "flight.threat.missile_launch": "true",
                "flight.threat.radar_lock": "true",
                "flight.threat.bearing_deg": "20",
            },
            {
                "aircraft": "FA-18C_hornet",
                "session": "s1",
                "flight.altitude_agl_m": "1000",
                "flight.altitude_msl_m": "1000",
                "flight.self.Position.x": "0",
                "flight.self.Position.z": "0",
                "flight.self.Heading": "0",
                "flight.ias_mps": "150",
            },
        ]
    )
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: next(ticks_state))
    monkeypatch.setattr(world_state, "read_dcs_shot_threat", lambda _p, _s, t: (t, ""))
    monkeypatch.setattr(
        auto_cms, "pick_dcs_cms_commands", lambda *_a: (("cms_chaff", "Dispense Chaff"),)
    )
    cms_settings = settings.model_copy(update={"auto_countermeasures": True})
    res_loop = solver_runner.run_dcs_waypoint_loop(
        cms_settings,
        "FA-18C_hornet",
        "s1",
        WaypointTarget(x_m=0.0, z_m=0.0, altitude_ft=3280.0, mode="navigate"),
        stop,
        ticks=3,
        dt_s=0.1,
    )
    assert res_loop["dodged"] is True
    assert res_loop["cms_fired"] == 1
    assert res_loop["arrived"] is True
    stop_now = threading.Event()
    stop_now.set()
    assert (
        solver_runner.run_dcs_waypoint_loop(
            settings, "FA-18C_hornet", "s1", WaypointTarget(), stop_now, ticks=2
        )["ticks"]
        == 0
    )
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {
            "aircraft": "FA-18C_hornet",
            "session": "s1",
            "flight.altitude_agl_m": "1000",
            "flight.altitude_msl_m": "1000",
            "flight.self.Position.x": "0",
            "flight.self.Position.z": "0",
            "flight.self.Heading": "0",
            "flight.ias_mps": "150",
        },
    )
    not_arr = solver_runner.run_dcs_waypoint_loop(
        settings,
        "FA-18C_hornet",
        "s1",
        WaypointTarget(x_m=90000.0, z_m=0.0, altitude_ft=20000.0, mode="navigate"),
        stop,
        ticks=1,
        dt_s=0.1,
    )
    assert not_arr["arrived"] is False


def test_solver_runner_radar_grid_audit_and_optional_sims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    stop = threading.Event()
    lock_seq = iter([{"LS_LOCK": 0}, {"LS_LOCK": 1}])
    monkeypatch.setattr(
        world_state.get_world_engine(), "read_dcs_bios_values", lambda *_a: next(lock_seq)
    )
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {
            "aircraft": "FA-18C_hornet",
            "session": "s1",
            "flight.self.Position.x": "0",
            "flight.self.Position.z": "0",
            "flight.self.Heading": "0",
            "flight.altitude_msl_m": "3000",
        },
    )
    monkeypatch.setattr(
        tactical,
        "fetch_tactical_snapshot",
        lambda _p: TacticalSnapshot(
            session="s1",
            model_time_s=10.0,
            own_coalition=2,
            contacts=(
                TacticalContact(
                    name="b1", type_name="MiG-29A", coalition=1, x=30000.0, y=5000.0, z=0.0
                ),
            ),
        ),
    )
    monkeypatch.setattr(flight_engineer, "handle_checklist_tool", lambda *_a: "Executed")
    r_res = solver_runner.run_dcs_radar_grid_lock(
        settings, "FA-18C_hornet", "s1", stop, max_attempts=3
    )
    assert r_res["locked"] is True
    assert r_res["attempts"] == 1
    monkeypatch.setattr(
        world_state.get_world_engine(), "read_dcs_bios_values", lambda *_a: {"LS_LOCK": 0}
    )
    r_miss = solver_runner.run_dcs_radar_grid_lock(
        settings, "FA-18C_hornet", "s1", stop, max_attempts=1
    )
    assert r_miss["locked"] is False

    monkeypatch.setattr(
        dcs_tools,
        "commands",
        lambda _p, _ac: [
            types.SimpleNamespace(
                interface="axis",
                label="Roll",
                identifier="ax_r",
                value_schema="",
                unavailable="",
            )
        ],
    )
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: str(t.identifier))
    dcs_aud = solver_runner.audit_aircraft_capabilities(tmp_path, "FA-18C_hornet", sim="dcs")
    assert dcs_aud["total_controls"] == 1
    assert "lock_next_target" in dcs_aud["checklists"]

    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: None)
    assert (
        solver_runner.audit_aircraft_capabilities(tmp_path, "BMS_F16", sim="bms")["total_controls"]
        == 0
    )
    assert solver_runner.step_optional_sim_dodge(settings, "bms") == {"sim": "bms", "online": False}

    fake_ctrl = types.SimpleNamespace(label="SimTMSUp Radar Gear CMS")
    fake_plug = types.SimpleNamespace(
        list_controls=lambda *_a, **_k: [fake_ctrl],
        read_state=lambda: None,
        dispense_cms=lambda *_a: "Sent CMS",
    )
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: fake_plug)
    bms_aud = solver_runner.audit_aircraft_capabilities(tmp_path, "BMS_F16", sim="bms")
    assert bms_aud["has_cms"]
    assert bms_aud["has_radar"]
    assert bms_aud["has_gear"]
    assert solver_runner.step_optional_sim_dodge(settings, "bms") == {"sim": "bms", "online": False}

    fake_plug.read_state = lambda: (
        FlightContext(sim="bms", aircraft="F-16C_50", airborne=True, heading_deg=0.0),
        ThreatState(missile_launch=True, radar_lock=True, bearing_deg=30.0),
    )
    cms_opt = settings.model_copy(update={"auto_countermeasures": True})
    d_no_cms = solver_runner.step_optional_sim_dodge(settings, "bms")
    assert d_no_cms["online"]
    assert d_no_cms["dispensed"] == ""
    d_ok = solver_runner.step_optional_sim_dodge(cms_opt, "bms")
    assert d_ok["online"]
    assert d_ok["dispensed"] == "Sent CMS"
    assert d_ok["dodge"] is not None

    fake_plug.dispense_cms = lambda *_a: (_ for _ in ()).throw(DcsctlError("fg"))
    assert solver_runner.step_optional_sim_dodge(cms_opt, "bms")["dispensed"].startswith("err:")
    fake_plug.read_state = lambda: (
        FlightContext(sim="bms", aircraft="F-16C_50", airborne=True, heading_deg=0.0),
        ThreatState(),
    )
    assert solver_runner.step_optional_sim_dodge(cms_opt, "bms")["cms_action"] == "none"


def test_pick_dcs_step_tool_guards_and_local_vector_fast_return(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t_rad = types.SimpleNamespace(
        label="Radar", identifier="d86", interface="bind", value_schema="", unavailable=""
    )
    t_knee = types.SimpleNamespace(
        label="Kneeboard ON/OFF",
        identifier="d1587",
        interface="bind",
        value_schema="",
        unavailable="",
    )
    t_aa = types.SimpleNamespace(
        label="Master Mode Button - A/A",
        identifier="d3001",
        interface="bind",
        value_schema="",
        unavailable="",
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [t_rad, t_knee, t_aa])
    monkeypatch.setattr(dcs_tools, "rank_commands", lambda pool, _q: list(pool))

    # Empty / stopword-only query returns None cleanly
    assert flight_engineer._pick_dcs_step_tool(tmp_path, "Su-33", "") == (None, False)
    assert flight_engineer._pick_dcs_step_tool(tmp_path, "Su-33", "on off mode") == (None, False)
    # Su-33 Radar On/Off resolves to exact 'Radar' bind
    picked, _ = flight_engineer._pick_dcs_step_tool(tmp_path, "Su-33", "Radar On/Off")
    assert picked is t_rad
    # Query with zero meaningful token overlap does NOT pick Kneeboard ON/OFF
    assert flight_engineer._pick_dcs_step_tool(tmp_path, "Su-33", "Laser Ranger On/Off") == (
        None,
        False,
    )
    # Query with meaningful token overlap picks ranked match
    picked_aa, _ = flight_engineer._pick_dcs_step_tool(tmp_path, "Su-33", "Master Mode")
    assert picked_aa is t_aa

    # Local LFM get_vector returns crisp summary directly without turn-2 escalation
    store = ChatStore(tmp_path)
    monkeypatch.setattr(
        sim_assistant,
        "_search_or_call",
        lambda *_a: {"found": True, "summary": "Bandit-1: heading 090, 12.0 NM."},
    )
    msg, still_local, payload = sim_assistant._step_tool(
        store,
        store.settings(),
        {"function": {"name": "get_vector", "arguments": '{"target": "bandit"}'}},
        "k",
        True,
        {},
        threading.Event(),
        "where is the closest bandit?",
    )
    assert msg == "Bandit-1: heading 090, 12.0 NM."
    assert still_local is True
    assert payload == {}
