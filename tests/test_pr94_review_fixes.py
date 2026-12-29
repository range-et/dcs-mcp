# SPDX-License-Identifier: GPL-3.0-or-later
"""Targeted regression and 100% branch-coverage tests for PR #94 review fixes (R1 & R2)."""

from __future__ import annotations

import importlib
import sqlite3
import sys
import threading
import time
import tkinter as tk
import types
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    bios,
    bios_mirror,
    chat_backend,
    chat_ui,
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    flight_engineer,
    flight_observation,
    highlight,
    hud_overlay,
    sapi_worker,
    sim_assistant,
    sim_registry,
    slash_commands,
    solver_runner,
    tactical,
    trace_store,
    tts,
    voice,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.assists import FlightContext, ThreatState, parse_dcs_threat_state
from dcsctl.core.chat import ChatSettings
from dcsctl.core.clickable import ClickableSwitch, find_clickable_switch
from dcsctl.core.control_index import expand_query_tokens
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.flight_phase import FlightPhase, classify_flight_phase, phase_control_relevance
from dcsctl.core.guided_coach import build_coach_session, check_coach_step_done
from dcsctl.core.routing_gate import RouteContext, decide_route, match_local_shortcut
from dcsctl.core.semantic_guard import is_mechanical_lock_mismatch, is_question_or_negated_action
from dcsctl.core.solvers import (
    Kinematics3D,
    PidState,
    RadarGridState,
    WaypointTarget,
    step_auto_dodge,
    step_radar_grid_search,
    step_waypoint_pid,
)
from dcsctl.core.tactical import (
    TacticalAirbase,
    TacticalContact,
    TacticalEvent,
    TacticalSnapshot,
    TacticalWaypoint,
    _pick_vector_target,
    is_ground_threat,
)
from dcsctl.core.voice import clean_transcript
from dcsctl.sims import bms as bms_mod
from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin


def test_solvers_gcas_wings_level_auto_dodge_and_grid_overflow() -> None:
    st = PidState()
    assert st.last_dispense_s < -1000.0
    bad_wp, st_same = step_waypoint_pid(Kinematics3D(), WaypointTarget(), st, dt_s=float("nan"))
    assert bad_wp.reason == "invalid_telemetry"
    assert st_same == st

    # GCAS terrain pull-up levels wings (desired_bank_deg == 0.0) before/while climbing
    gcas_cmd, _ = step_waypoint_pid(
        Kinematics3D(
            altitude_msl_ft=250.0,
            altitude_agl_ft=200.0,
            heading_deg=0.0,
            bank_deg=45.0,
            ias_kt=300.0,
        ),
        WaypointTarget(x_m=0.0, z_m=18520.0, altitude_ft=5000.0),
        st,
    )
    assert gcas_cmd.reason == "gcas_pullup"
    assert gcas_cmd.desired_bank_deg == 0.0
    assert gcas_cmd.desired_pitch_deg >= 8.0

    # Smooth continuous bank on notch and safe +4 deg pitch when AGL is None
    ctx = FlightContext(airborne=True, heading_deg=90.0)
    kin_notch = Kinematics3D(airborne=True, heading_deg=90.0, altitude_agl_ft=None)
    thr_notch = ThreatState(
        missile_launch=True, radar_lock=True, bearing_deg=0.0, bearing_frame="compass"
    )
    cmd_notch, _, _ = step_auto_dodge(ctx, kin_notch, thr_notch, PidState(), now_s=1.0)
    assert cmd_notch is not None
    assert abs(cmd_notch.desired_bank_deg) < 1.0
    assert cmd_notch.desired_pitch_deg == 4.0

    # step_auto_dodge requires BOTH ctx.airborne and kin.airborne
    cmd_gnd, _, st_gnd = step_auto_dodge(
        FlightContext(airborne=False, heading_deg=90.0), kin_notch, thr_notch, PidState(), now_s=2.0
    )
    assert cmd_gnd is None
    assert st_gnd.dodge_active is False

    # Radar grid search tolerates non-numeric and 'inf' (OverflowError) plan fields
    act_bad, _ = step_radar_grid_search({"count": "bad"}, RadarGridState(), locked=False)
    act_inf, _ = step_radar_grid_search({"count": "inf"}, RadarGridState(), locked=False)
    assert act_bad["action"] == "search_sweep"
    assert act_inf["action"] == "search_sweep"


def test_routing_gate_shortcuts_vector_carrier_and_flight_phase(tmp_path: Path) -> None:
    plug = NuclearOptionPlugin(
        telemetry_path=tmp_path / "t.json",
        bindings={b.name: b for b in DEFAULT_BINDINGS},
        send_key=lambda _b: None,
    )
    for proc in ("aa_lock", "lock_next_target", "landing", "defensive_cms"):
        sess = build_coach_session("FS-20", proc, "no-1", mode="auto", sim="nuclear_option")
        assert sess is not None
        assert sess.sim == "nuclear_option"
        for step in sess.steps:
            assert step.command_query.startswith("sim:nuclear_option:")
            ctrl_id = step.command_query.removeprefix("sim:nuclear_option:")
            assert plug._find_binding(ctrl_id) is not None

    # "pop the board" must NOT become "pop the boat"
    assert clean_transcript("pop the board") == "pop the board"
    assert clean_transcript("return to the board") == "return to the boat"

    # Zero-regex routing: speech always goes directly to cloud LLM when configured.
    assert match_local_shortcut("vector to Kutaisi") == ("", "")
    assert match_local_shortcut("vector to WP 2") == ("", "")
    assert match_local_shortcut("vector to carrier") == ("", "")

    rctx = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Master Arm",))
    for phrase in (
        "can we skip this step?",
        "should I cancel the checklist?",
        "don't cancel the checklist",
        "stop the checklist",
        "how do I cold start?",
    ):
        dec = decide_route(phrase, True, True, rctx)
        assert dec.target == "cloud"
        assert dec.reason == "cloud_direct"

    # Real DCS SHIP/AIRDROME category resolution: carrier named 'STN' resolves for 'boat'/'carrier'.
    snap_cat = TacticalSnapshot(
        session="s-cat",
        model_time_s=10.0,
        own_coalition=2,
        airbases=(
            TacticalAirbase(name="STN", coalition=2, x=20000.0, y=0.0, z=0.0, category="SHIP"),
            TacticalAirbase(
                name="Batumi", coalition=2, x=5000.0, y=0.0, z=0.0, category="AIRDROME"
            ),
        ),
    )
    assert _pick_vector_target(snap_cat, "boat", 0.0, 0.0)[0] == "STN"  # type: ignore[index]
    assert _pick_vector_target(snap_cat, "stennis", 0.0, 0.0)[0] == "STN"  # type: ignore[index]
    assert _pick_vector_target(snap_cat, "airbase", 0.0, 0.0)[0] == "Batumi"  # type: ignore[index]

    # Sukhumi routes to airbase; 'carrier' prefers carrier over closer land airbase
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        airbases=(
            TacticalAirbase(name="Sukhumi-Babushara", coalition=2, x=1000.0, y=0.0, z=0.0),
            TacticalAirbase(name="CVN-71 Theodore Roosevelt", coalition=2, x=8000.0, y=0.0, z=0.0),
        ),
        contacts=(
            TacticalContact(name="b1", type_name="Su-27", coalition=1, x=5000.0, y=5000.0, z=0.0),
        ),
    )
    picked = _pick_vector_target(snap, "Sukhumi", 0.0, 0.0)
    assert picked is not None
    assert picked[:2] == ("Sukhumi-Babushara", "airbase")
    picked_cvn = _pick_vector_target(snap, "carrier", 0.0, 0.0)
    assert picked_cvn is not None
    assert picked_cvn[:2] == ("CVN-71 Theodore Roosevelt", "airbase")

    # L4: Mission brief mentioning '10 nm' or 'SAM/Ground' does not falsely trigger WVR/A2G
    fctx = FlightContext(
        aircraft="FA-18C_hornet", session="s1", airborne=True, altitude_agl_ft=8000.0
    )
    assert (
        classify_flight_phase(
            fctx, ThreatState(), tactical_summary="Mission brief: Fly north 10 nm to WP1"
        ).phase
        == "cruise_nav"
    )
    assert (
        classify_flight_phase(
            fctx,
            ThreatState(),
            tactical_summary="Mission brief: Avoid SAM/Ground threats | No threats.",
        ).phase
        == "cruise_nav"
    )


def test_enabled_sims_offline_fallback_and_bms_vector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim_registry, "list_active_sim_controls", lambda *_a, **_k: None)
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: None)
    with pytest.raises(DcsctlError, match="No active simulator session"):
        dcs_tools.browse_command_tree(tmp_path, enabled_sims=("bms",))
    with pytest.raises(DcsctlError, match="No active simulator session"):
        dcs_tools.get_vector(tmp_path, "bandit", enabled_sims=("nuclear_option",))

    # H4: offline DCS identity falls back to active BMS/NO controls (and keeps DCS offline if none)
    monkeypatch.setattr(
        dcs_tools, "identity", lambda _p: {"aircraft": "FA-18C_hornet", "session": "offline"}
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [])
    monkeypatch.setattr(dcs_tools, "load_keybind_map", lambda _p, _ac: {})
    offline_dcs = dcs_tools.browse_command_tree(tmp_path)
    assert offline_dcs["aircraft"] == "FA-18C_hornet"
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {
            "aircraft": "F-16C_50",
            "session": "bms-3d-1",
            "commands": [{"label": "Landing Gear", "category": "Gear"}],
        },
    )
    live_bms = dcs_tools.browse_command_tree(tmp_path)
    assert live_bms["session"] == "bms-3d-1"

    # M2: BMS in-3D with no contacts returns BMS dict instead of raising DCS error
    monkeypatch.setattr(
        tactical,
        "fetch_tactical_snapshot",
        lambda _p: (_ for _ in ()).throw(DcsctlError("DCS offline")),
    )
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda _s: types.SimpleNamespace(
            active_vector=lambda _t: {
                "found": False,
                "in_3d": True,
                "session": "bms-3d-2",
                "summary": "No active BMS steerpoint or RWR emitter bearing available.",
            }
        ),
    )
    bms_vec = dcs_tools.get_vector(tmp_path, "bandit")
    assert bms_vec["sim"] == "bms"
    assert bms_vec["session"] == "bms-3d-2"
    assert bms_vec["found"] is False


def test_ops_tool_guards_and_semantic_step_picker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    s_nodir = ChatSettings(dcs_dir="", cockpit_commands=True)
    store.save_settings(s_nodir)
    with pytest.raises(ValueError, match="DCS Saved Games folder"):
        sim_assistant._ops_tool(
            store, s_nodir, "highlight_switch", {"query": "Master Arm"}, threading.Event()
        )
    with pytest.raises(ValueError, match="DCS Saved Games folder"):
        sim_assistant._ops_tool(
            store, s_nodir, "spawn_aircraft", {"aircraft": "MiG-29A"}, threading.Event()
        )
    s_dir = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    store.save_settings(s_dir)
    for bad_dist in (True, "not-a-number"):
        with pytest.raises(ValueError, match="numeric distance_nm"):
            sim_assistant._ops_tool(
                store,
                s_dir,
                "spawn_aircraft",
                {"aircraft": "MiG-29A", "distance_nm": bad_dist},
                threading.Event(),
            )
    for act, ut in (
        ("do_it", "do not do it"),
        ("next", "should we go to the next step?"),
        ("skip", "can we skip this step?"),
        ("cancel", "should I cancel the checklist?"),
        ("cancel", "don't cancel the checklist"),
    ):
        with pytest.raises(ValueError, match="question or negated"):
            sim_assistant._ops_tool(
                store, s_dir, "coach_procedure", {"action": act}, threading.Event(), "c", ut
            )
    with pytest.raises(ValueError, match="question or negated"):
        sim_assistant._ops_tool(
            store,
            s_dir,
            "highlight_switch",
            {"query": "Master Arm"},
            threading.Event(),
            "c",
            "don't highlight master arm",
        )
    monkeypatch.setattr(flight_engineer, "handle_checklist_tool", lambda *_a: "Cancelled.")
    out_cancel, _ = sim_assistant._ops_tool(
        store,
        s_dir,
        "coach_procedure",
        {"action": "cancel"},
        threading.Event(),
        "c",
        "stop coaching",
    )
    assert out_cancel == "Cancelled."

    called_kw: list[dict[str, Any]] = []

    def _fake_call(_p: Path, _n: str, _a: dict[str, Any], **kw: Any) -> dict[str, Any]:
        called_kw.append(kw)
        return {"found": False}

    monkeypatch.setattr(sim_assistant, "call", _fake_call)
    sim_assistant._search_or_call(
        ChatSettings(dcs_dir=str(tmp_path), enabled_sims=("bms",)),
        "get_vector",
        {"target": "stpt"},
        "vector to stpt",
    )
    assert called_kw == [{"enabled_sims": ("bms",)}]

    # Semantic guard filters opposite-direction tool candidates in _pick_dcs_step_tool
    fake_down = types.SimpleNamespace(
        label="Landing Gear Down",
        interface="bind",
        identifier="g_dn",
        value_schema="",
        unavailable="",
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [fake_down])
    monkeypatch.setattr(dcs_tools, "rank_commands", lambda pool, _q: list(pool))
    assert flight_engineer._pick_dcs_step_tool(tmp_path, "FA-18C_hornet", "Landing Gear Up") == (
        None,
        False,
    )


def test_highlight_and_trace_store_schema_resilience(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # M3: highlight.auto_box_control handles empty and OSError from load_aircraft_clickable
    highlight._CLICKABLE_CACHE.clear()
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"phase": "simulation", "multiplayer": "false", "real_time": "1.0"},
    )
    monkeypatch.setattr(
        dcs_runtime, "find_install", lambda: types.SimpleNamespace(path=str(tmp_path))
    )
    monkeypatch.setattr(highlight, "load_aircraft_clickable", lambda *_a: ())
    assert highlight.auto_box_control(tmp_path, "FA-18C_hornet", "Master Arm") == ""
    assert (
        str(tmp_path),
        str(tmp_path.resolve()),
        "FA-18C_hornet",
    ) not in highlight._CLICKABLE_CACHE
    monkeypatch.setattr(
        highlight,
        "load_aircraft_clickable",
        lambda *_a: (_ for _ in ()).throw(OSError("unreadable")),
    )
    assert highlight.auto_box_control(tmp_path, "FA-18C_hornet", "Master Arm") == ""

    # H6: trace_store._ensure_schema handles duplicate col, other OperationalError, & recreated DB
    store = ChatStore(tmp_path / "ts")
    with store.connect() as db:
        db.execute(
            "CREATE TABLE llm_usage(seq INTEGER PRIMARY KEY, provider TEXT, model TEXT, "
            "prompt_tokens INTEGER, completion_tokens INTEGER, cost_usd REAL, created REAL)"
        )
    orig_connect = store.connect

    class _DupConn:
        def __init__(self, cm: Any) -> None:
            self._cm = cm
            self._real: Any = None

        def __enter__(self) -> _DupConn:
            self._real = self._cm.__enter__()
            return self

        def __exit__(self, *a: Any) -> Any:
            return self._cm.__exit__(*a)

        def executescript(self, sql: str) -> Any:
            return self._real.executescript(sql)

        def execute(self, sql: str, *a: Any) -> Any:
            if sql.startswith("ALTER TABLE"):
                raise sqlite3.OperationalError("duplicate column name: tier")
            return self._real.execute(sql, *a)

    monkeypatch.setattr(store, "connect", lambda: _DupConn(orig_connect()))
    trace_store._ensure_schema(store)

    class _ErrConn(_DupConn):
        def execute(self, sql: str, *a: Any) -> Any:
            if sql.startswith("ALTER TABLE"):
                raise sqlite3.OperationalError("disk I/O error")
            return self._real.execute(sql, *a)

    monkeypatch.setattr(store, "connect", lambda: _ErrConn(orig_connect()))
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        trace_store._ensure_schema(store)
    monkeypatch.setattr(store, "connect", orig_connect)
    store.path.unlink()
    trace_store._ensure_schema(store)
    assert store.path.is_file()
    assert trace_store.classify_llm_tier("openrouter", "mistralai/mistral-large-123b") == "frontier"


def test_voice_lock_and_tts_barge_in_race(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # H5: FasterWhisperTranscriber._get_model holds self._lock across model construction
    tr = voice.FasterWhisperTranscriber()
    lock_held: list[bool] = []

    class _LockedModel:
        def __init__(self, *_a: Any, **_k: Any) -> None:
            lock_held.append(tr._lock.locked())

    monkeypatch.setattr(
        importlib, "import_module", lambda _n: types.SimpleNamespace(WhisperModel=_LockedModel)
    )
    tr._get_model("tiny.en")
    assert lock_held == [True]

    # H7: SpeechQueue atomic _cancel_armed prevents speak() from wiping concurrent interrupt()
    monkeypatch.setattr(sys, "platform", "win32")
    sapi_called: list[str] = []

    def _record_sapi(_w: Any, text: str, *_a: Any, **_k: Any) -> bool:
        sapi_called.append(text)
        return True

    monkeypatch.setattr(tts, "speak_with_persistent_sapi", _record_sapi)
    wsb = tts.WindowsSapiBackend(female=True)
    wsb._worker = types.SimpleNamespace(cancel=lambda: None)  # type: ignore[assignment]
    sq_w = tts.SpeechQueue(backend=wsb)
    orig_wsb_speak = wsb.speak

    def _raced_wsb_speak(text: str) -> None:
        sq_w.interrupt(clear_queue=False)
        orig_wsb_speak(text)

    wsb.speak = _raced_wsb_speak  # type: ignore[method-assign]
    sq_w.enqueue("Interrupted before SAPI")
    sq_w.speak_next()
    assert sapi_called == []
    orig_wsb_speak("Direct SAPI")
    assert sapi_called == ["Direct SAPI"]

    fb_called: list[str] = []
    fb = types.SimpleNamespace(speak=fb_called.append, interrupt=lambda: None)
    kb = tts.KokoroBackend(model_dir=tmp_path, fallback=fb)
    sq_k = tts.SpeechQueue(backend=kb)
    orig_kb_speak = kb.speak

    def _raced_kb_speak(text: str) -> None:
        sq_k.interrupt(clear_queue=False)
        orig_kb_speak(text)

    kb.speak = _raced_kb_speak  # type: ignore[method-assign]
    sq_k.enqueue("Interrupted before Kokoro")
    sq_k.speak_next()
    assert fb_called == []
    orig_kb_speak("Direct Kokoro")
    assert fb_called == ["Direct Kokoro"]


def test_sapi_close_radar_grid_and_checklist_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # PersistentSapiWorker.close suppresses OSError on stream close and waits on process
    closed: list[str] = []
    bad_stream = types.SimpleNamespace(
        write=lambda _s: 1,
        flush=lambda: None,
        close=lambda: (_ for _ in ()).throw(OSError("broken pipe")),
    )
    fake_proc = types.SimpleNamespace(
        stdin=bad_stream,
        stdout=bad_stream,
        poll=lambda: None,
        terminate=lambda: closed.append("term"),
        wait=lambda timeout=0.5: closed.append(f"wait:{timeout}"),
    )
    sw = sapi_worker.PersistentSapiWorker()
    sw._proc = fake_proc  # type: ignore[assignment]
    sw.close()
    assert closed == ["term", "wait:0.5"]

    # M4: execute_checklist_auto aborts immediately when stop is set mid-checklist
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    coach = build_coach_session("FA-18C_hornet", "aa_lock", "s1", mode="auto")
    assert coach is not None
    stopped = threading.Event()
    stopped.set()
    with pytest.raises(InterruptedError, match="Command cancelled"):
        flight_engineer.execute_checklist_auto(settings, coach, stopped)

    # M1: solver_runner forwards target_index & elev_pulses to handle_checklist_tool
    assert solver_runner._read_dcs_lock_state(tmp_path, "F-16C_50", "s1") is False
    r_stop = solver_runner.run_dcs_radar_grid_lock(settings, "FA-18C_hornet", "s1", stopped)
    assert r_stop["attempts"] == 0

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
    seen_args: list[dict[str, Any]] = []

    def _record_checklist(_s: Any, args: dict[str, Any], _st: Any) -> str:
        seen_args.append(dict(args))
        return "Executed"

    monkeypatch.setattr(flight_engineer, "handle_checklist_tool", _record_checklist)
    seq_post = iter([{"LS_LOCK": 0}, {"LS_LOCK": 1}])
    monkeypatch.setattr(
        world_state.get_world_engine(), "read_dcs_bios_values", lambda *_a: next(seq_post)
    )
    stop_wait = threading.Event()
    monkeypatch.setattr(stop_wait, "wait", lambda _t=None: True)
    r_post = solver_runner.run_dcs_radar_grid_lock(
        settings, "FA-18C_hornet", "s1", stop_wait, target_index=2, max_attempts=3
    )
    assert r_post["locked"] is True
    assert r_post["attempts"] == 1
    assert seen_args[0]["procedure"] == "aa_lock"
    assert seen_args[0]["target_index"] == 2
    assert isinstance(seen_args[0]["elev_pulses"], int)


def test_world_state_ir_shot_coalition_filter_and_bms_wrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # H3: read_dcs_shot_threat classifies IR missiles as ir_threat=True, radar_lock=False
    ir_snap = TacticalSnapshot(
        session="s1",
        model_time_s=20.0,
        own_coalition=2,
        player_name="Player",
        contacts=(
            TacticalContact(name="b1", type_name="MiG-29A", coalition=1, x=1000.0, y=5000.0, z=0.0),
        ),
        events=(
            TacticalEvent(
                event_id=1,
                kind="SHOT",
                model_time_s=19.0,
                initiator="b1",
                target="Player",
                weapon="R-73",
            ),
        ),
        airbases=(
            TacticalAirbase(name="RedBase", coalition=1, x=500.0, y=0.0, z=0.0),
            TacticalAirbase(name="BlueBase", coalition=2, x=5000.0, y=0.0, z=-1.0),
        ),
    )
    monkeypatch.setattr(
        world_state, "_load_fresh_tactical_snapshot", lambda _p, _st: (ir_snap, 0.0, 0.0, 0.0)
    )
    thr_ir, alert_ir = world_state.read_dcs_shot_threat(tmp_path, {}, ThreatState())
    assert thr_ir.missile_launch is True
    assert thr_ir.ir_threat is True
    assert thr_ir.radar_lock is False
    assert "R-73" in alert_ir
    dodge_ir, _, _ = step_auto_dodge(
        FlightContext(airborne=True, heading_deg=0.0),
        Kinematics3D(airborne=True, heading_deg=0.0, altitude_agl_ft=5000.0),
        thr_ir,
        PidState(),
        now_s=20.0,
    )
    assert dodge_ir is not None
    assert dodge_ir.throttle_cmd == 0.35
    assert dodge_ir.reason == "auto_dodge_ir_break"

    # L2: _parse_dcs_tactical_file filters enemy airbases and wraps 359.99 deg to 000
    t_str = world_state._parse_dcs_tactical_file(tmp_path, {})
    assert "BlueBase" in t_str
    assert "RedBase" not in t_str
    assert "brg 000" in t_str

    # L2 & M2: BMS active_vector in-3D empty and RWR bearing wrap (% 360)
    fd = bms_mod.BmsFlightData()
    fd.hsiBits = bms_mod.HSIBIT_FLYING
    fd.RwrObjectCount = 1
    fd.RWRsymbol[0] = 29
    fd.bearing[0] = -0.001
    fd.lethality[0] = 1.0
    fd.selected[0] = 1
    assert "brg 000" in bms_mod.format_rwr_picture(fd, 0.0)
    fd_empty = bms_mod.BmsFlightData()
    fd_empty.hsiBits = bms_mod.HSIBIT_FLYING
    plug_bms = bms_mod.BmsSimPlugin(
        reader=lambda name, _sz: bytes(fd_empty) if name == bms_mod.SHM_FLIGHT_DATA else None
    )
    vec_empty = plug_bms.active_vector("bandit")
    assert vec_empty["found"] is False
    assert vec_empty["in_3d"] is True
    assert vec_empty["session"] == "bms-3d-1"


def test_world_engine_hud_overlay_and_chat_ui_poll_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # WorldEngine._get_bios_catalog caches non-None catalogs
    eng = world_state.WorldEngine()
    defs = tmp_path / "bios_defs"
    defs.mkdir()
    monkeypatch.setattr(bios, "definitions", lambda _p: defs)
    fake_cat: Any = object()
    monkeypatch.setattr(bios, "load_catalog", lambda _d, _ac: fake_cat)
    assert eng._get_bios_catalog(tmp_path, "FA-18C_hornet") is fake_cat
    assert eng._get_bios_catalog(tmp_path, "FA-18C_hornet") is fake_cat

    # GuidedCoachController CAS guards during concurrent cancel in advance() and poll_progress()
    monkeypatch.setattr(world_state.get_world_engine(), "read_dcs_bios_values", lambda *_a: {})
    ctrl = world_state.GuidedCoachController()
    ctrl.start(tmp_path, "FA-18C_hornet", "aa_lock", "s1")
    monkeypatch.setattr(ctrl, "_box_step", lambda p, _nxt, **_k: (ctrl.cancel(p), "")[1])
    assert ctrl.advance(tmp_path) == ""

    ctrl.start(tmp_path, "FA-18C_hornet", "aa_lock", "s1")
    monkeypatch.setattr(
        world_state.get_world_engine(),
        "read_dcs_bios_values",
        lambda *_a: {"MASTER_MODE_AA_LT": 1},
    )
    assert ctrl.poll_progress(tmp_path, FlightContext(aircraft="FA-18C_hornet", session="s1")) == ""

    # HudOverlay: pre-window render guard, hidden row text clear, and persistent history restore
    class _FakeVar:
        def __init__(self, value: str = "") -> None:
            self._v = value

        def set(self, value: str) -> None:
            self._v = value

        def get(self) -> str:
            return self._v

    monkeypatch.setattr(tk, "StringVar", _FakeVar)
    ov = hud_overlay.HudOverlay(MagicMock(), enabled=False)
    ov._render_banner_widgets(True, "#ffffff")
    monkeypatch.setattr(ov, "_ensure_window", lambda: None)
    monkeypatch.setattr(ov, "_reposition", lambda: None)
    ov._enabled = True
    ov.show_banner("ok", "JOKER", "Persistent line", ttl_s=120)
    ov.show_banner("listening", "MIC", "Listening...", ttl_s=3)
    ov.tick(now=time.monotonic() + 10.0)
    assert ov._banner_expires_at == 0.0
    assert ov._title_var.get() == "JOKER"
    ov._enabled = False
    ov.show_banner("listening", "MIC", "Listening again", ttl_s=3)
    ov.tick(now=time.monotonic() + 20.0)
    assert ov._banner_expires_at == 0.0

    # ChatWindow._poll does not reschedule root.after when stop is already set
    fake_win = types.SimpleNamespace(
        store=types.SimpleNamespace(settings=lambda: ChatSettings(dcs_dir=str(tmp_path))),
        hud_overlay=types.SimpleNamespace(tick=lambda: None),
        jobs=[],
        _drain_queued_voice_and_status=lambda _s: None,
        _poll_world=lambda _s: None,
        _poll_native=lambda: None,
        _poll_auto_cms=lambda: None,
        _poll_flight_engineer=lambda: None,
        _poll_completion=lambda: None,
        stop=threading.Event(),
        root=MagicMock(),
    )
    fake_win.stop.set()
    chat_ui.ChatWindow._poll(fake_win)  # type: ignore[arg-type]
    fake_win.root.after.assert_not_called()


def test_round3_coach_safety_and_cas_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #1: coach_procedure enforces commands_enabled & dcs_dir, never touches highlight/CWD
    hl_calls: list[str] = []

    def _rec_clear(*_a: Any, **_k: Any) -> None:
        hl_calls.append("clear")

    def _rec_box(*_a: Any, **_k: Any) -> str:
        hl_calls.append("box")
        return "PNT_1"

    monkeypatch.setattr(highlight, "clear_highlight", _rec_clear)
    monkeypatch.setattr(highlight, "auto_box_control", _rec_box)
    world_state.reset_coach_controller()
    ro_settings = ChatSettings(dcs_dir="", cockpit_commands=False, enabled_sims=("dcs", "bms"))
    out = flight_engineer.handle_checklist_tool(
        ro_settings,
        {
            "action": "start",
            "procedure": "carrier_launch",
            "coach_mode": "coach",
            "aircraft": "FA-18C_hornet",
        },
        threading.Event(),
    )
    assert "Step 1/" in out
    assert hl_calls == []
    assert flight_engineer.handle_checklist_tool(
        ro_settings, {"action": "cancel"}, threading.Event()
    )
    assert hl_calls == []
    with pytest.raises(ValueError, match="DCS Saved Games folder"):
        flight_engineer.handle_checklist_tool(
            ChatSettings(dcs_dir="", cockpit_commands=True, enabled_sims=("dcs",)),
            {
                "action": "start",
                "procedure": "carrier_launch",
                "coach_mode": "auto",
                "aircraft": "FA-18C_hornet",
            },
            threading.Event(),
        )
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"phase": "simulation", "multiplayer": "false", "real_time": "1.0"},
    )
    ctrl = world_state.GuidedCoachController()
    ctrl.start(tmp_path, "FA-18C_hornet", "aa_lock", "s1", allow_highlight=True)
    hl_calls.clear()

    def _box_and_cancel(p: Path | None, _nxt: Any, **_k: Any) -> str:
        ctrl.cancel(p, allow_highlight=False)
        return "PNT_BOXED"

    monkeypatch.setattr(ctrl, "_box_step", _box_and_cancel)
    assert ctrl.advance(tmp_path, allow_highlight=True) == ""
    assert "clear" in hl_calls
    # MEDIUM #6: concurrent replacement session must NOT have its highlight wiped
    ctrl._session = build_coach_session("FA-18C_hornet", "aa_lock", "s1", mode="coach")
    hl_calls.clear()

    def _box_and_replace(_p: Path | None, _nxt: Any, **_k: Any) -> str:
        ctrl._session = build_coach_session("FA-18C_hornet", "case1_landing", "s1", mode="coach")
        return "PNT_OLD"

    monkeypatch.setattr(ctrl, "_box_step", _box_and_replace)
    assert ctrl.advance(tmp_path, allow_highlight=True) == ""
    assert hl_calls == []
    # MEDIUM #3: multiplayer bridge status suppresses clear_highlight completely
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"phase": "simulation", "multiplayer": "true", "real_time": "1.0"},
    )
    ctrl.cancel(tmp_path, allow_highlight=True)
    assert hl_calls == []
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"phase": "simulation", "multiplayer": "false", "real_time": "1.0"},
    )
    ctrl._session = build_coach_session("FA-18C_hornet", "aa_lock", "s1", mode="coach")
    monkeypatch.setattr(ctrl, "_box_step", _box_and_cancel)
    hl_calls.clear()
    monkeypatch.setattr(
        world_state.get_world_engine(),
        "read_dcs_bios_values",
        lambda *_a: {"MASTER_MODE_AA_LT": 1},
    )
    assert ctrl.poll_progress(tmp_path, FlightContext(aircraft="FA-18C_hornet", session="s1")) == ""
    assert "clear" in hl_calls


def test_round3_ownship_validation_and_fallback_barge_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #2: get_vector refuses fabricated (0,0) vector when ownship fails / session mismatches
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        contacts=(
            TacticalContact(name="b1", type_name="Su-27", coalition=1, x=18520.0, y=5000.0, z=0.0),
        ),
    )
    monkeypatch.setattr(tactical, "fetch_tactical_snapshot", lambda _p: snap)
    monkeypatch.setattr(
        flight_observation,
        "snapshot",
        lambda _p: (_ for _ in ()).throw(InvalidInputError("ownship unavailable")),
    )
    with pytest.raises(InvalidInputError, match="ownship unavailable"):
        dcs_tools.get_vector(tmp_path, "bandit", enabled_sims=("dcs",))
    monkeypatch.setattr(flight_observation, "snapshot", lambda _p: {"session": "s2", "fields": {}})
    with pytest.raises(InvalidInputError, match="session changed"):
        dcs_tools.get_vector(tmp_path, "bandit", enabled_sims=("dcs",))
    monkeypatch.setattr(
        flight_observation,
        "snapshot",
        lambda _p: {"session": "s1", "fields": {"self.Position.x": True}},
    )
    with pytest.raises(InvalidInputError, match="Ownship position"):
        dcs_tools.get_vector(tmp_path, "bandit", enabled_sims=("dcs",))

    # HIGH #3: KokoroBackend fallback respects concurrent SpeechQueue.interrupt()
    monkeypatch.setattr(sys, "platform", "win32")
    sapi_spoken: list[str] = []

    def _rec_sapi(_w: Any, txt: str, *_a: Any, **_k: Any) -> bool:
        sapi_spoken.append(txt)
        return True

    monkeypatch.setattr(tts, "speak_with_persistent_sapi", _rec_sapi)
    fb_wsb = tts.WindowsSapiBackend(female=True)
    fb_wsb._worker = types.SimpleNamespace(cancel=lambda: None)  # type: ignore[assignment]
    kb = tts.KokoroBackend(model_dir=tmp_path / "missing", fallback=fb_wsb)
    sq = tts.SpeechQueue(backend=kb)
    orig_fb_speak = fb_wsb.speak

    def _raced_fb(txt: str) -> None:
        sq.interrupt(clear_queue=False)
        orig_fb_speak(txt)

    monkeypatch.setattr(fb_wsb, "speak", _raced_fb)
    sq.enqueue("Cancelled mid-fallback")
    sq.speak_next()
    assert sapi_spoken == []
    assert not fb_wsb._cancel_armed.is_set()
    monkeypatch.setattr(fb_wsb, "speak", orig_fb_speak)
    kb.speak("Direct after queue")
    assert sapi_spoken == ["Direct after queue"]


def test_round3_routing_tree_tactical_step_tool_and_sapi_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # MEDIUM #4: PersistentSapiWorker.cancel is non-blocking when lock is held
    sw = sapi_worker.PersistentSapiWorker()
    sw._speaking_direct = True
    sw._lock.acquire()
    try:
        t0 = time.monotonic()
        sw.cancel()
        assert time.monotonic() - t0 < 0.2
    finally:
        sw._lock.release()
    sw._speaking_direct = False
    sw.cancel()

    # MEDIUM #5 & #6: zero-regex speech routing; dont/not/belay blocked by semantic guard
    assert match_local_shortcut("where is the nearest airport?") == ("", "")
    assert match_local_shortcut("where is the nearest tanker?") == ("", "")
    assert match_local_shortcut("where is the closest friendly?") == ("", "")
    rctx = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Master Arm",))
    for phrase in (
        "dont cancel the checklist",
        "better not cancel the checklist",
        "belay cancel coach",
    ):
        assert decide_route(phrase, True, True, rctx).target == "cloud"
    store = ChatStore(tmp_path)
    s_dir = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    store.save_settings(s_dir)
    for phrase in ("dont cancel the checklist", "better not cancel the checklist"):
        with pytest.raises(ValueError, match="question or negated"):
            sim_assistant._ops_tool(
                store,
                s_dir,
                "coach_procedure",
                {"action": "cancel"},
                threading.Event(),
                "c",
                phrase,
            )

    # MEDIUM #7: browse_command_tree falls back to live BMS when aircraft matches & DCS is offline
    monkeypatch.setattr(
        dcs_tools, "resolve_aircraft", lambda _p, ac: {"aircraft": "F-16C_50", "session": "offline"}
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [])
    monkeypatch.setattr(dcs_tools, "load_keybind_map", lambda _p, _ac: {})
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {
            "aircraft": "F-16C_50",
            "session": "bms-3d-1",
            "commands": [{"label": "Radar Range", "category": "Radar"}],
        },
    )
    res_match = dcs_tools.browse_command_tree(
        tmp_path, branch="bvr_radar", aircraft="F-16C_50", enabled_sims=("dcs", "bms")
    )
    assert res_match["session"] == "bms-3d-1"
    res_other = dcs_tools.browse_command_tree(
        tmp_path, aircraft="A-10C_2", enabled_sims=("dcs", "bms")
    )
    assert res_other["session"] == "offline"

    # MEDIUM #8: tactical_brief respects enabled_sims (does not query disabled BMS)
    bms_loaded: list[str] = []

    def _fake_load_plugin(sim: str) -> Any:
        bms_loaded.append(sim)
        return types.SimpleNamespace(rwr_picture=lambda: "SA-2")

    monkeypatch.setattr(
        tactical,
        "fetch_tactical_snapshot",
        lambda _p: (_ for _ in ()).throw(DcsctlError("DCS offline")),
    )
    monkeypatch.setattr(sim_registry, "load_plugin", _fake_load_plugin)
    with pytest.raises(DcsctlError, match="DCS offline"):
        dcs_tools.tactical_brief(tmp_path, "picture", enabled_sims=("dcs",))
    assert bms_loaded == []
    with pytest.raises(DcsctlError, match="No active simulator session"):
        dcs_tools.tactical_brief(tmp_path, "picture", enabled_sims=("nuclear_option",))

    # LOW #3: local get_vector found=False escalates with cloud key, returns local without key
    monkeypatch.setattr(
        sim_assistant,
        "_search_or_call",
        lambda *_a: {"found": False, "summary": "No matching vector target."},
    )
    done_esc, still_local, payload = sim_assistant._step_tool(
        store,
        s_dir,
        {"function": {"name": "get_vector", "arguments": '{"target": "radar"}'}},
        "sk-key",
        True,
        {},
        threading.Event(),
        "which way to turn off the radar?",
    )
    assert done_esc is None
    assert still_local is False
    assert payload["found"] is False
    done_loc, loc_flag, _ = sim_assistant._step_tool(
        store,
        s_dir,
        {"function": {"name": "get_vector", "arguments": '{"target": "radar"}'}},
        "",
        True,
        {},
        threading.Event(),
        "vector to radar",
    )
    assert done_loc == "No matching vector target."
    assert loc_flag is True


def test_round4_waypoints_salute_highlight_slash_and_low_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #1: 0-indexed DCS waypoints (WP0, WP1, WP2) never suffer off-by-one hijack
    wp_snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        waypoints=(
            TacticalWaypoint(name="WP0", x=0.0, y=0.0, z=0.0),
            TacticalWaypoint(name="WP1", x=18520.0, y=3000.0, z=0.0),
            TacticalWaypoint(name="WP2", x=37040.0, y=3000.0, z=0.0),
        ),
    )
    p1 = _pick_vector_target(wp_snap, "wp1", 0.0, 0.0)
    p2 = _pick_vector_target(wp_snap, "waypoint 2", 0.0, 0.0)
    assert p1 is not None
    assert p1[0] == "WP1"
    assert p2 is not None
    assert p2[0] == "WP2"
    assert _pick_vector_target(wp_snap, "wp3", 0.0, 0.0) is None
    wp_tens = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        waypoints=(
            TacticalWaypoint(name="WP11", x=5000.0, y=0.0, z=0.0),
            TacticalWaypoint(name="WP1", x=1000.0, y=0.0, z=0.0),
        ),
    )
    pt1 = _pick_vector_target(wp_tens, "wp1", 0.0, 0.0)
    assert pt1 is not None
    assert pt1[0] == "WP1"

    # HIGH #2: carrier_launch Salute uses flight_check='airborne' and refuses idle RPM < 90%
    for ac in ("FA-18C_hornet", "F-14B", "A-4E-C"):
        sess = build_coach_session(ac, "carrier_launch", "s1", mode="auto")
        assert sess is not None
        salute = next(s for s in sess.steps if "salute" in s.command_query.lower())
        assert salute.flight_check == "airborne"
        assert not check_coach_step_done(salute, {}, FlightContext(airborne=False, rpm_pct=98.0))
        assert check_coach_step_done(salute, {}, FlightContext(airborne=True, rpm_pct=98.0))
    hornet_launch = build_coach_session("FA-18C_hornet", "carrier_launch", "s1", mode="auto")
    assert hornet_launch is not None
    salute_only = hornet_launch.model_copy(update={"current_index": len(hornet_launch.steps) - 1})
    monkeypatch.setattr(
        world_state.get_world_engine(),
        "latest",
        lambda: world_state.WorldSnapshot(
            session="s1", context=FlightContext(session="s1", airborne=False, rpm_pct=65.0)
        ),
    )
    with pytest.raises(ValueError, match="RPM >= 90%"):
        flight_engineer.execute_checklist_auto(
            ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True),
            salute_only,
            threading.Event(),
        )

    # MEDIUM #4: highlight_switch works for BMS-only users with dcs_dir='' and skips disabled DCS
    store = ChatStore(tmp_path)
    s_bms = ChatSettings(dcs_dir="", enabled_sims=("bms",))
    store.save_settings(s_bms)
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {
            "aircraft": "F-16C_50",
            "session": "bms-3d-1",
            "commands": [{"label": "Radar Range", "bindings": ["F3"]}],
        },
    )
    hl_msg, _ = sim_assistant._ops_tool(
        store, s_bms, "highlight_switch", {"query": "radar"}, threading.Event()
    )
    assert hl_msg is not None
    assert "Radar Range" in hl_msg
    monkeypatch.setattr(sim_registry, "list_active_sim_controls", lambda *_a, **_k: None)
    with pytest.raises(InvalidInputError, match="No active simulator session"):
        cockpit_ops.highlight_switch(tmp_path, "radar", enabled_sims=("bms",))

    # MEDIUM #5: /picture works via slash_commands.reply for BMS users with dcs_dir=''
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda _s: types.SimpleNamespace(rwr_picture=lambda: "SA-2 at 12 o'clock"),
    )
    chat_id = store.new_chat()
    pic_out = slash_commands.reply(store, chat_id, "/picture", threading.Event())
    assert pic_out is not None
    assert "SA-2" in pic_out


def test_round4_detected_module_curly_apostrophe_and_nan_alt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # LOW #1, #3, #4: detected_module skips disabled DCS; curly apostrophe blocked; NaN alt safe
    store = ChatStore(tmp_path)
    s_bms = ChatSettings(dcs_dir="", enabled_sims=("bms",))
    store.save_settings(s_bms)
    monkeypatch.setattr(sim_registry, "detected_optional_sim_label", lambda _sims: "")
    assert "waiting for enabled simulator" in chat_backend.detected_module(
        str(tmp_path), enabled_sims=("bms",)
    )
    rctx = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Master Arm",))
    assert decide_route("don\u2019t cancel coach", True, True, rctx).target == "cloud"
    with pytest.raises(ValueError, match="question or negated"):
        sim_assistant._ops_tool(
            store,
            s_bms,
            "coach_procedure",
            {"action": "cancel"},
            threading.Event(),
            "c",
            "don\u2019t cancel coach",
        )
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"flight.altitude_msl_m": "nan"},
    )
    wp_snap = TacticalSnapshot(session="s1", model_time_s=10.0)
    monkeypatch.setattr(
        world_state,
        "_load_fresh_tactical_snapshot",
        lambda _p, _st: (wp_snap, 0.0, 0.0, 0.0),
    )
    plan = flight_engineer._read_dcs_radar_plan(tmp_path, 0)
    assert plan is not None
    assert plan["count"] == 0


def test_round5_polite_negation_ir_threats_mcp_salute_and_waypoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #1: polite-negation requests are strictly blocked as 'negated'
    for phrase in (
        "can you not drop the gear?",
        "would you mind not dropping the gear?",
        "could you please not launch?",
        "could you not lock him up?",
    ):
        assert is_question_or_negated_action(phrase) == "negated"
    rctx = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Gear Down",))
    assert decide_route("can you not drop the gear?", True, True, rctx).target == "cloud"

    # HIGH #2 & MEDIUM #4: IR missile_type sets ir_threat=True without radar_lock; Auto-Dodge evades
    ir_thr = parse_dcs_threat_state(
        {
            "flight.threat.missile_launch": "true",
            "flight.threat.radar_lock": "false",
            "flight.threat.missile_type": "R-73",
            "flight.threat.bearing_deg": "45",
        }
    )
    assert ir_thr.missile_launch is True
    assert ir_thr.ir_threat is True
    assert ir_thr.radar_lock is False
    cmd_ir, _, _ = step_auto_dodge(
        FlightContext(airborne=True, heading_deg=0.0),
        Kinematics3D(airborne=True, heading_deg=0.0, altitude_agl_ft=5000.0),
        ir_thr,
        PidState(),
        now_s=10.0,
    )
    assert cmd_ir is not None
    assert cmd_ir.throttle_cmd == 0.35
    assert cmd_ir.reason == "auto_dodge_ir_break"
    cmd_ir_only, _, st_ir = step_auto_dodge(
        FlightContext(airborne=True, heading_deg=0.0),
        Kinematics3D(airborne=True, heading_deg=0.0, altitude_agl_ft=5000.0),
        ThreatState(ir_threat=True, missile_launch=False, bearing_deg=30.0),
        PidState(),
        now_s=12.0,
    )
    assert cmd_ir_only is not None
    assert st_ir.dodge_active is True
    rad_thr = parse_dcs_threat_state(
        {"flight.threat.missile_launch": "true", "flight.threat.missile_type": "AIM-120C"}
    )
    assert rad_thr.radar_lock is True
    assert rad_thr.ir_threat is False

    # HIGH #3: headless MCP execute_checklist_auto falls back to fresh_bridge_status / optional sim
    monkeypatch.setattr(world_state.get_world_engine(), "latest", lambda: None)
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"session": "s1", "flight.engine.RPM.left": "65.0"},
    )
    hornet_launch = build_coach_session("FA-18C_hornet", "carrier_launch", "s1", mode="auto")
    assert hornet_launch is not None
    salute_only = hornet_launch.model_copy(update={"current_index": len(hornet_launch.steps) - 1})
    with pytest.raises(ValueError, match="RPM >= 90%"):
        flight_engineer.execute_checklist_auto(
            ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True),
            salute_only,
            threading.Event(),
        )
    no_sess = build_coach_session("FS-20", "landing", "no-1", mode="auto", sim="nuclear_option")
    assert no_sess is not None
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _sims: (None, FlightContext(sim="nuclear_option", gear_down=True), ThreatState()),
    )
    monkeypatch.setattr(flight_engineer, "_execute_checklist_step", lambda *_a, **_k: "Done")
    out_no = flight_engineer.execute_checklist_auto(
        ChatSettings(dcs_dir="", cockpit_commands=True, enabled_sims=("nuclear_option",)),
        no_sess,
        threading.Event(),
        sim="nuclear_option",
    )
    assert "Executed checklist" in out_no
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda _sims: None)
    assert (
        flight_engineer._resolve_checklist_context(
            ChatSettings(dcs_dir="", enabled_sims=("nuclear_option",)),
            no_sess,
            "nuclear_option",
            None,
        )
        is None
    )

    # MEDIUM #6: suffixed waypoints ('WP0 - Takeoff', 'WP1 - Ingress') and TP1 isolation
    suff_snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        waypoints=(
            TacticalWaypoint(name="WP0 - Takeoff", x=0.0, y=0.0, z=0.0),
            TacticalWaypoint(name="WP1 - Ingress", x=18520.0, y=3000.0, z=0.0),
            TacticalWaypoint(name="WP2 - Target", x=37040.0, y=3000.0, z=0.0),
        ),
    )
    s1 = _pick_vector_target(suff_snap, "wp1", 0.0, 0.0)
    s2 = _pick_vector_target(suff_snap, "wp2", 0.0, 0.0)
    assert s1 is not None
    assert s1[0] == "WP1 - Ingress"
    assert s2 is not None
    assert s2[0] == "WP2 - Target"
    assert _pick_vector_target(suff_snap, "wp3", 0.0, 0.0) is None
    tp_snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        waypoints=(
            TacticalWaypoint(name="Takeoff", x=0.0, y=0.0, z=0.0),
            TacticalWaypoint(name="IP", x=10000.0, y=3000.0, z=0.0),
            TacticalWaypoint(name="TP1", x=20000.0, y=0.0, z=0.0),
        ),
    )
    t_wp1 = _pick_vector_target(tp_snap, "wp1", 0.0, 0.0)
    t_tp1 = _pick_vector_target(tp_snap, "tp1", 0.0, 0.0)
    assert t_wp1 is not None
    assert t_wp1[0] == "Takeoff"
    assert t_tp1 is not None
    assert t_tp1[0] == "TP1"


def test_round6_unlock_hijack_live_context_dcs_ir_tokens_neg_vector_and_bms_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #1: break/drop/cancel radar lock NEVER hijacks into aa_lock checklist
    rctx = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Undesignate / Break Lock",))
    for phrase in (
        "break radar lock",
        "drop radar lock",
        "cancel radar lock",
        "can you break radar lock?",
        "how do i break radar lock?",
    ):
        assert match_local_shortcut(phrase) == ("", "")
        assert decide_route(phrase, True, True, rctx).local_mode != "checklist"
    assert match_local_shortcut("lock him up") == ("", "")

    # HIGH #2: _resolve_checklist_context & _skip_satisfied_steps prefer live fresh status
    stale_snap = world_state.WorldSnapshot(
        sim="dcs", session="s1", context=FlightContext(session="s1", airborne=False, rpm_pct=96.0)
    )
    monkeypatch.setattr(world_state.get_world_engine(), "latest", lambda: stale_snap)
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"session": "s1", "flight.engine.RPM.left": "65.0"},
    )
    hornet_launch = build_coach_session("FA-18C_hornet", "carrier_launch", "s1", mode="auto")
    assert hornet_launch is not None
    salute_only = hornet_launch.model_copy(update={"current_index": len(hornet_launch.steps) - 1})
    with pytest.raises(ValueError, match="RPM >= 90%"):
        flight_engineer.execute_checklist_auto(
            ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True),
            salute_only,
            threading.Event(),
        )
    # Matching WorldEngine fallback is used only when fresh_bridge_status is unavailable
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: None)
    assert (
        flight_engineer._resolve_checklist_context(
            ChatSettings(dcs_dir=str(tmp_path)), hornet_launch, "dcs", tmp_path
        )
        == stale_snap.context
    )
    # Empty session does not leak cross-sim Nuclear Option WorldEngine snapshot
    no_snap = world_state.WorldSnapshot(
        sim="nuclear_option", session="", context=FlightContext(sim="nuclear_option", rpm_pct=99.0)
    )
    monkeypatch.setattr(world_state.get_world_engine(), "latest", lambda: no_snap)
    empty_sess = build_coach_session("FA-18C_hornet", "aa_lock", "", mode="coach")
    assert empty_sess is not None
    assert (
        flight_engineer._resolve_checklist_context(
            ChatSettings(dcs_dir=str(tmp_path)), empty_sess, "dcs", tmp_path
        )
        is None
    )
    # _skip_satisfied_steps uses live fresh_bridge_status when available
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"session": "s1", "flight.mechanical.gear.value": "0.0"},
    )
    takeoff = build_coach_session("F-15C", "takeoff", "s1", mode="coach")
    assert takeoff is not None
    skipped = world_state.GuidedCoachController()._skip_satisfied_steps(tmp_path, takeoff)
    assert skipped.current_index >= 1

    # MEDIUM #3: DCS internal IR missile database tokens classify as IR without radar_lock
    for mtype in (
        "weapons.missiles.AIM_9X",
        "AIM_9P5",
        "P_73",
        "P_60",
        "P_27T",
        "P_27TE",
        "R_550",
        "FIM_92C",
        "MIM_72G",
    ):
        t = parse_dcs_threat_state(
            {"flight.threat.missile_launch": "true", "flight.threat.missile_type": mtype}
        )
        assert t.ir_threat is True
        assert t.radar_lock is False

    # MEDIUM #4 + LOW #1: negated vector shortcuts & Nuclear Option vector shortcuts escalate
    for phrase in (
        "dont give me a vector to WP1",
        "never vector me to home",
        "can you not vector me to home?",
    ):
        assert decide_route(phrase, True, True, rctx).target == "cloud"
    no_rctx = RouteContext(
        aircraft="FS-20",
        is_dcs=False,
        supports_power=False,
        candidates=("- sim:nuclear_option:g: Gear",),
    )
    assert decide_route("vector to home", True, True, no_rctx).target == "cloud"

    # MEDIUM #5 / Round 9 verified BMS callbacks (SimArmMasterArm / SimSafeMasterArm, optional)
    bms_land = build_coach_session("F-16C_50", "landing", "bms-1", mode="auto", sim="bms")
    assert bms_land is not None
    arm_safe_step = next(s for s in bms_land.steps if "Master Arm" in s.title)
    assert arm_safe_step.command_query == "sim:bms:SimSafeMasterArm"
    assert arm_safe_step.optional is True
    bms_aa = build_coach_session("F-16C_50", "aa_lock", "bms-1", mode="auto", sim="bms")
    assert bms_aa is not None
    arm_on_step = next(s for s in bms_aa.steps if "Master Arm" in s.title)
    assert arm_on_step.command_query == "sim:bms:SimArmMasterArm"
    assert arm_on_step.optional is True


def test_round7_unlock_rank_and_semantic_guards() -> None:
    # HIGH #1: drop/clear/cancel/release radar lock ranks unlock #1 and blocks acquire/fire
    assert "undesignate" in expand_query_tokens("drop radar lock")[1]
    assert "undesignate" not in expand_query_tokens("drop bombs")[1]

    def _mk_tool(lbl: str, cid: str = "x", iface: str = "bind") -> Any:
        return types.SimpleNamespace(
            identifier=cid,
            label=lbl,
            category="HOTAS",
            interface=iface,
            value_schema="",
            unavailable="",
        )

    f18_tools = [
        _mk_tool("Sensor Control Switch - Right", "scs_r"),
        _mk_tool("Throttle Designator Controller - Depress", "tdc"),
        _mk_tool("Undesignate/Nose Wheel Steer Switch", "undes"),
    ]
    assert dcs_tools.rank_commands(f18_tools, "drop radar lock")[0].identifier == "undes"
    f16_tools = [
        _mk_tool("Target Management Switch - Up", "tms_up"),
        _mk_tool("Target Management Switch - Down", "tms_dn"),
    ]
    assert dcs_tools.rank_commands(f16_tools, "clear radar lock")[0].identifier == "tms_dn"
    f15_tools = [
        _mk_tool("Target Lock", "lock"),
        _mk_tool("Target Unlock", "unlock"),
        _mk_tool("Return To Search", "rts"),
    ]
    assert dcs_tools.rank_commands(f15_tools, "cancel radar lock")[0].identifier in (
        "unlock",
        "rts",
    )
    assert is_mechanical_lock_mismatch("clear radar lock", "Target Lock", "F-15C") == (
        "break_lock_opposite_control"
    )
    assert (
        is_mechanical_lock_mismatch("break radar lock", "Target Management Switch - Up", "F-16C_50")
        == "break_lock_opposite_control"
    )
    assert (
        is_mechanical_lock_mismatch(
            "drop radar lock", "Sensor Control Switch - Right", "FA-18C_hornet"
        )
        == "break_lock_opposite_control"
    )
    assert (
        is_mechanical_lock_mismatch("release radar lock", "Weapon Release Button", "FA-18C_hornet")
        == "lock_weapon_fire_mismatch"
    )


def test_round7_takeoff_ground_pin_live_f14_peek_and_sim_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #2: takeoff auto-checklist on runway runs ground prep & defers airborne cleanup
    sent_steps: list[tuple[str, Any]] = []
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {
            "session": "s1",
            "flight.altitude_agl_m": "2.0",
            "flight.mechanical.gear.value": "1.0",
        },
    )
    monkeypatch.setattr(
        dcs_tools,
        "commands",
        lambda *_a: [
            types.SimpleNamespace(
                identifier="FLAP_SW",
                label="FLAP Switch",
                category="Flight",
                interface="set_state",
                value_schema='{"type":"integer"}',
                unavailable="",
            ),
            types.SimpleNamespace(
                identifier="gear_up",
                label="Landing Gear Control Handle - UP",
                category="Gear",
                interface="bind",
                value_schema="",
                unavailable="",
            ),
        ],
    )
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: t.identifier)

    def _rec_exec(_s: Any, cid: str, val: Any, *_a: Any) -> str:
        sent_steps.append((cid, val))
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _rec_exec)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "")
    hornet_to = build_coach_session("FA-18C_hornet", "takeoff", "s1", mode="auto")
    assert hornet_to is not None
    to_out = flight_engineer.execute_checklist_auto(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True), hornet_to, threading.Event()
    )
    assert sent_steps == [("FLAP_SW", 1)]
    assert "Gear UP (after liftoff)" in to_out
    assert "Flaps AUTO (after liftoff)" in to_out

    # HIGH #3: _resolve_active_target pins live cockpit unit name when pin_live=True
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"aircraft": "F-14A-135-GR", "session": "s1"},
    )
    cfg = ChatSettings(dcs_dir=str(tmp_path), enabled_sims=("dcs", "nuclear_option"))
    assert flight_engineer._resolve_active_target(cfg, {"aircraft": "F-14"}, pin_live=True) == (
        "dcs",
        "F-14A-135-GR",
        "s1",
    )
    assert flight_engineer._resolve_active_target(cfg, {"aircraft": "F-16"}, pin_live=False) == (
        "dcs",
        "F-16C_50",
        "s1",
    )
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: None)
    fake_no = types.SimpleNamespace(sim_id="nuclear_option", display_name="Nuclear Option")
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda *_a: (
            fake_no,
            FlightContext(sim="nuclear_option", aircraft="FS-12 Revoker", session="no-1"),
            ThreatState(),
        ),
    )
    assert flight_engineer._resolve_active_target(cfg, {"aircraft": "Revoker"}, pin_live=True) == (
        "nuclear_option",
        "FS-12 Revoker",
        "no-1",
    )
    assert (
        flight_engineer._resolve_active_target(cfg, {"aircraft": "Revoker"}, pin_live=False)[0]
        == "nuclear_option"
    )

    # HIGH #4: WorldEngine passes exact F-14 variant unit name to BiosMirror.peek()
    peeked: list[tuple[str, str]] = []
    eng = world_state.WorldEngine()
    monkeypatch.setattr(
        eng, "_get_bios_catalog", lambda _p, _ac: types.SimpleNamespace(control=lambda _c: None)
    )

    def _rec_peek(sess: str, ac: str) -> tuple[Any, int]:
        peeked.append((sess, ac))
        return MagicMock(), 0

    monkeypatch.setattr(bios_mirror.get_mirror(), "peek", _rec_peek)
    eng.read_dcs_cockpit_state(
        tmp_path, {"aircraft": "F-14A-135-GR", "session": "s1"}, ThreatState()
    )
    eng.read_dcs_bios_values(tmp_path, "F-14A-135-GR", "s1", ("PLT_MASTER_ARM_SW",))
    assert peeked == [("s1", "F-14A-135-GR"), ("s1", "F-14A-135-GR")]

    # MEDIUM #5: optional-sim session guard & cross-sim coach poll_progress cancel
    fake_bms = types.SimpleNamespace(sim_id="bms", display_name="Falcon BMS")
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda *_a: (
            fake_bms,
            FlightContext(sim="bms", aircraft="F-16C_50", session="bms-2"),
            ThreatState(),
        ),
    )
    monkeypatch.setattr(world_state.get_world_engine(), "latest", lambda: None)
    bms_old = build_coach_session("F-16C_50", "landing", "bms-1", mode="auto", sim="bms")
    assert bms_old is not None
    assert (
        flight_engineer._resolve_checklist_context(
            ChatSettings(dcs_dir="", enabled_sims=("bms",)), bms_old, "bms", None
        )
        is None
    )
    ctrl = world_state.GuidedCoachController()
    ctrl.start(None, "F-16C_50", "landing", "", mode="coach", sim="bms", allow_highlight=False)
    assert ctrl.active() is not None
    assert (
        ctrl.poll_progress(None, FlightContext(sim="dcs", session=""), allow_highlight=False) == ""
    )
    assert ctrl.active() is None


def test_round8_coach_pin_possessive_unlock_ground_threat_and_bios_acft_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #1: handle_coach_tool preserves live-pinned aircraft on coach start, honors list override
    ctrl = world_state.get_coach_controller()
    ctrl.cancel(None, allow_highlight=False)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "")
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"aircraft": "F-14A-135-GR", "session": "s1"},
    )
    cfg = ChatSettings(
        dcs_dir=str(tmp_path),
        cockpit_commands=True,
        teaching_mode=True,
        enabled_sims=("dcs", "nuclear_option"),
    )
    flight_engineer.handle_checklist_tool(
        cfg, {"action": "start", "procedure": "aa_lock", "aircraft": "F-14"}, threading.Event()
    )
    active_f14 = ctrl.active()
    assert active_f14 is not None
    assert active_f14.aircraft == "F-14A-135-GR"
    listed = flight_engineer.handle_checklist_tool(
        cfg, {"action": "list", "aircraft": "F-16"}, threading.Event()
    )
    assert "F-16C_50" in listed
    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a: None)
    fake_no = types.SimpleNamespace(sim_id="nuclear_option", display_name="Nuclear Option")
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda *_a: (
            fake_no,
            FlightContext(sim="nuclear_option", aircraft="FS-12 Revoker", session="no-1"),
            ThreatState(),
        ),
    )
    flight_engineer.handle_checklist_tool(
        cfg, {"action": "start", "procedure": "aa_lock", "aircraft": "Revoker"}, threading.Event()
    )
    active_no = ctrl.active()
    assert active_no is not None
    assert active_no.aircraft == "FS-12 Revoker"
    ctrl.cancel(None, allow_highlight=False)

    # MEDIUM #2: possessive/lock-less break-lock guards & F-16 release radar lock ranking
    for phrase, lbl, ac in (
        ("drop my radar lock", "Target Lock", "F-15C"),
        ("drop my radar lock", "Target Management Switch - Up", "F-16C_50"),
        ("drop my radar lock", "Sensor Control Switch - Right", "FA-18C_hornet"),
        ("break my lock", "Target Lock", "F-15C"),
        ("unlock radar", "Target Lock", "F-15C"),
        ("undesignate target", "Sensor Control Switch - Right", "FA-18C_hornet"),
    ):
        assert is_mechanical_lock_mismatch(phrase, lbl, ac) == "break_lock_opposite_control"
    assert (
        is_mechanical_lock_mismatch(
            "release my radar lock", "Weapon Release Button", "FA-18C_hornet"
        )
        == "lock_weapon_fire_mismatch"
    )
    f16_cat = [
        types.SimpleNamespace(
            identifier="wpn_rel",
            label="Weapon Release Button",
            category="HOTAS",
            interface="bind",
            value_schema="",
            unavailable="",
        ),
        types.SimpleNamespace(
            identifier="tms_dn",
            label="Target Management Switch - Down",
            category="HOTAS",
            interface="bind",
            value_schema="",
            unavailable="",
        ),
    ]
    assert dcs_tools.rank_commands(f16_cat, "release radar lock")[0].identifier == "tms_dn"

    # MEDIUM #3: word-boundary ground-threat detection keeps Tornado/Predator/Strike Eagle airborne
    for air_type in (
        "Tornado GR4",
        "Tornado IDS",
        "MQ-1A Predator",
        "RQ-1A Predator",
        "F-22A Raptor",
        "F-15E Strike Eagle",
        "KC-135 Stratotanker",
        "A-4E-C Skyhawk",
        "UH-60L Black Hawk",
    ):
        assert not is_ground_threat(
            TacticalContact(name="a", type_name=air_type, coalition=1, x=0, y=3000, z=0)
        )
    for sam_type in ("Tor 9A331", "Kub 1S91 str", "Hawk sr", "S-300PS 5P85C ln", "T-72B"):
        assert is_ground_threat(
            TacticalContact(name="s", type_name=sam_type, coalition=1, x=0, y=10, z=0)
        )

    # LOW #4a + #4b: runway Flaps AUTO defers even if BIOS=2; read_dcs_bios_values ACFT guard
    hornet_to = build_coach_session("FA-18C_hornet", "takeoff", "s1", mode="auto")
    assert hornet_to is not None
    assert (
        flight_engineer._precheck_step(
            hornet_to, hornet_to.steps[2], {"FLAP_SW": 2}, FlightContext(airborne=False)
        )
        == "Flaps AUTO (after liftoff)"
    )
    eng = world_state.WorldEngine()
    fake_out = types.SimpleNamespace(read=lambda _m: 1)
    fake_cat = types.SimpleNamespace(control=lambda _c: types.SimpleNamespace(outputs=(fake_out,)))
    monkeypatch.setattr(eng, "_get_bios_catalog", lambda _p, _ac: fake_cat)
    wrong_mem = MagicMock()
    wrong_mem.string.return_value = "F-16C_50"
    monkeypatch.setattr(bios_mirror.get_mirror(), "peek", lambda _s, _a: (wrong_mem, 5))
    assert eng.read_dcs_bios_values(tmp_path, "FA-18C_hornet", "s1", ("MASTER_ARM_SW",)) == {}
    f14_mem = MagicMock()
    f14_mem.string.return_value = "F-14B"
    monkeypatch.setattr(bios_mirror.get_mirror(), "peek", lambda _s, _a: (f14_mem, 5))
    assert eng.read_dcs_bios_values(tmp_path, "F-14A-135-GR", "s1", ("PLT_MASTER_ARM_SW",)) == {
        "PLT_MASTER_ARM_SW": 1
    }


def test_round9_f14_bms_routing_cancel_ground_threats_p51_and_do_it_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Finding #1: F-14B Master Arm polarity (0=ARM, 1=OFF) & native cover-open bind preserved
    f14_aa = build_coach_session("F-14B", "aa_lock", "s1", mode="auto")
    assert f14_aa is not None
    arm_step = f14_aa.steps[0]
    assert arm_step.bios_field == "PLT_MASTER_ARM_SW"
    assert arm_step.bios_target == "==0"
    assert check_coach_step_done(arm_step, {"PLT_MASTER_ARM_SW": 0}) is True
    assert check_coach_step_done(arm_step, {"PLT_MASTER_ARM_SW": 1}) is False

    # Findings #2 & #3: BMS real FlightData.h ECM bitmask (0x4000000) & no fake MiscBits Master Arm
    assert bms_mod.LIGHTBIT_ECM == 0x4000000
    notes_flcs = bms_mod._extract_ded_notes(
        bms_mod.BmsFlightData(lightBits=0x20000000), bms_mod.BmsFlightData2(miscBits=0x08)
    )
    assert "ECM XMIT" not in notes_flcs
    assert not any("Master Arm" in n for n in notes_flcs)

    # Finding #4: deselect radar lock & non-execution scenario/workflow/keybind/highlight route safe
    rctx = RouteContext(aircraft="FA-18C_hornet", is_dcs=True, candidates=("- d1: Test",))
    for phrase in (
        "deselect radar lock",
        "radar lock keybind",
        "build a cold start scenario",
        "carrier launch workflow",
        "case 1 landing workflow",
        "highlight cold start",
    ):
        assert match_local_shortcut(phrase) == ("", "")
        assert decide_route(phrase, True, True, rctx).local_mode != "checklist"
    assert decide_route("radar lock keybind", True, True, rctx).target == "cloud"

    # Finding #5: possessive/article cancel phrases allowed, cancel that stays negated
    for ok_phrase in ("cancel my radar lock", "cancel the lock", "cancel dogfight override"):
        assert is_question_or_negated_action(ok_phrase) == ""
    assert is_question_or_negated_action("cancel that") == "negated"

    # Finding #6: underscore-delimited DCS SAM/AAA units detected without matching airborne aircraft
    for sam_type in (
        "NASAMS_LN_B",
        "NASAMS_Radar_MPQ64F1",
        "NASAMS_Command_Post",
        "rapier_fsa_launcher",
        "S-200_Launcher",
        "P14_SR",
        "S_75M_Volhov",
        "ZSU_57_2",
        "BTR_D",
    ):
        assert is_ground_threat(
            TacticalContact(name="s", type_name=sam_type, coalition=1, x=0, y=10, z=0)
        )

    # Finding #7: P-51D landing checklist commands Flaps Down (not ambiguous Flaps Control Handle)
    p51_land = build_coach_session("P-51D", "landing", "s1", mode="auto")
    assert p51_land is not None
    assert p51_land.steps[1].command_query == "Flaps Down"

    # Finding #8: action="do_it" clears stale checklist if active sim, aircraft, or session changed
    ctrl = world_state.get_coach_controller()
    ctrl.cancel(None, allow_highlight=False)
    ctrl.start(None, "F-16C_50", "aa_lock", "bms-1", mode="coach", sim="bms", allow_highlight=False)
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"aircraft": "FA-18C_hornet", "session": "dcs-9"},
    )
    out = flight_engineer.handle_checklist_tool(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True),
        {"action": "do_it"},
        threading.Event(),
    )
    assert "Cleared stale checklist" in out
    assert ctrl.active() is None


def test_round10_dual_airborne_clickable_safety_a4e_f16_jfs_and_do_it_hl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HIGH #1: dual-purpose airborne controls (Undesignate/NWS, Paddle, MSL STEP) never suppressed
    dual_cases: tuple[tuple[FlightPhase, str, str], ...] = (
        ("bvr_combat", "Undesignate/Nose Wheel Steer Switch", "break radar lock"),
        ("wvr_dogfight", "Autopilot/Nosewheel Steering Disengage (Paddle) Switch", "autopilot off"),
        ("bvr_combat", "NWS A/R DISC MSL STEP Button", "missile step"),
        ("cruise_nav", "Autopilot Reference / Nosewheel Steering Toggle", "autopilot engage"),
    )
    for phase, lbl, ut in dual_cases:
        assert phase_control_relevance(phase, lbl, ut, under_threat=True) >= 0

    # HIGH #2: find_clickable_switch never boxes Jettison/Emergency/Disconnect/Wrong HUD mode
    sws = (
        ClickableSwitch(element_name="PTR-LARMS-CNPJETT-601", hint="CANOPY JETTISON T-Handle"),
        ClickableSwitch(element_name="PTR-LARMS-CNPOPN-600", hint="Canopy Handle, UP/DOWN"),
        ClickableSwitch(element_name="PNT_1240", hint="Emergency Landing Gear Release Handle"),
        ClickableSwitch(element_name="PNT_8", hint="Landing Gear Handle"),
        ClickableSwitch(element_name="PNT_1012", hint="HUD Air-to-Ground Mode"),
        ClickableSwitch(element_name="PNT_1013", hint="HUD Air-to-Air Mode"),
        ClickableSwitch(element_name="PNT_TACAN_LEVER_PILOT", hint="TACAN Channel Lever (Ones)"),
        ClickableSwitch(element_name="PNT_238", hint="Hook Lever"),
        ClickableSwitch(element_name="pnt_103", hint="Battery Disconnect"),
        ClickableSwitch(element_name="pnt_103_1", hint="Battery Connect"),
        ClickableSwitch(element_name="pnt_67_0", hint="Gun And Camera Off"),
        ClickableSwitch(element_name="pnt_67_1", hint="Gun And Camera On"),
    )
    assert find_clickable_switch(sws, "Canopy Handle")[0].element_name == "PTR-LARMS-CNPOPN-600"
    assert find_clickable_switch(sws, "Landing Gear")[0].element_name == "PNT_8"
    assert find_clickable_switch(sws, "HUD Air-to-Air Mode")[0].element_name == "PNT_1013"
    assert find_clickable_switch(sws, "Hook Lever")[0].element_name == "PNT_238"
    assert find_clickable_switch(sws, "Battery Connect")[0].element_name == "pnt_103_1"
    assert find_clickable_switch(sws, "Gun And Camera On")[0].element_name == "pnt_67_1"
    assert (
        find_clickable_switch(
            (ClickableSwitch(element_name="pnt_1", hint="HUD Bright"),), "HUD Mode"
        )
        == ()
    )

    # HIGH #3 & MEDIUM #4: A-4E-C Starter uses START (not ABORT); F-16C JFS uses BIOS value 0
    a4_cold = build_coach_session("A-4E-C", "cold_start", "s1", mode="auto")
    assert a4_cold is not None
    assert a4_cold.steps[0].command_query == "Engine Starter Switch - START"
    f16_cold = build_coach_session("F-16C_50", "cold_start", "s1", mode="auto")
    assert f16_cold is not None
    assert f16_cold.steps[1].command_query == "JFS Switch, START 1/OFF/START 2"
    assert f16_cold.steps[1].command_value == "0"

    # MEDIUM #5: do_it stale cancel respects commands_enabled=False (no highlight clear write)
    hl_clears: list[Any] = []

    def _rec_clear(*a: Any) -> str:
        hl_clears.append(a)
        return ""

    monkeypatch.setattr(highlight, "clear_highlight", _rec_clear)
    ctrl = world_state.get_coach_controller()
    ctrl.cancel(None, allow_highlight=False)
    ctrl.start(None, "FA-18C_hornet", "aa_lock", "s-old", mode="coach", allow_highlight=False)
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda *_a: {"aircraft": "FA-18C_hornet", "session": "s-new"},
    )
    out = flight_engineer.handle_checklist_tool(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=False),
        {"action": "do_it"},
        threading.Event(),
    )
    assert "Cleared stale checklist" in out
    assert hl_clears == []
    # LOW tactical SHORAD coverage
    for unit in ("SNR_75V", "M1097 Avenger", "M48 Chaparral", "M6 Linebacker", "Vulcan"):
        assert is_ground_threat(
            TacticalContact(name="s", type_name=unit, coalition=1, x=0, y=10, z=0)
        )
