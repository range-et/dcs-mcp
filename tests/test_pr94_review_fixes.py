# SPDX-License-Identifier: GPL-3.0-or-later
"""Targeted regression and 100% branch-coverage tests for PR #94 Round-1 review fixes."""

from __future__ import annotations

import sqlite3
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
    chat_ui,
    dcs_runtime,
    dcs_tools,
    flight_engineer,
    highlight,
    hud_overlay,
    sapi_worker,
    sim_assistant,
    sim_registry,
    solver_runner,
    tactical,
    trace_store,
    tts,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.assists import FlightContext, ThreatState
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.flight_phase import classify_flight_phase
from dcsctl.core.guided_coach import build_coach_session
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
    TacticalSnapshot,
    _pick_vector_target,
)
from dcsctl.core.voice import clean_transcript
from dcsctl.sims.nuclear_option import DEFAULT_BINDINGS, NuclearOptionPlugin


def test_solvers_finite_guards_smooth_notch_and_safe_agl() -> None:
    st = PidState()
    assert st.last_dispense_s < -1000.0
    bad_wp, st_same = step_waypoint_pid(Kinematics3D(), WaypointTarget(), st, dt_s=float("nan"))
    assert bad_wp.reason == "invalid_telemetry"
    assert st_same == st

    # Smooth continuous bank on notch (no bang-bang flip) and safe +4 deg pitch when AGL is None
    ctx = FlightContext(airborne=True, heading_deg=90.0)
    kin_notch = Kinematics3D(airborne=True, heading_deg=90.0, altitude_agl_ft=None)
    thr_notch = ThreatState(
        missile_launch=True, radar_lock=True, bearing_deg=0.0, bearing_frame="compass"
    )
    cmd_notch, _, _ = step_auto_dodge(ctx, kin_notch, thr_notch, PidState(), now_s=1.0)
    assert cmd_notch is not None
    assert abs(cmd_notch.desired_bank_deg) < 1.0
    assert cmd_notch.desired_pitch_deg == 4.0

    # Non-finite unvalidated kinematics guard in step_auto_dodge
    kin_nan = Kinematics3D.model_construct(
        airborne=True, heading_deg=float("nan"), bank_deg=0.0, pitch_deg=0.0, altitude_agl_ft=5000.0
    )
    cmd_nan, _, st_nan = step_auto_dodge(ctx, kin_nan, thr_notch, PidState(), now_s=2.0)
    assert cmd_nan is not None
    assert cmd_nan.reason == "invalid_telemetry"
    assert st_nan.dodge_active is False

    # Radar grid search tolerates non-numeric plan fields via _as_int fallback
    act_bad, _ = step_radar_grid_search({"count": "bad"}, RadarGridState(), locked=False)
    assert act_bad["action"] == "search_sweep"


def test_nuclear_option_checklists_and_voice_tactical_guards(tmp_path: Path) -> None:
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

    # Sukhumi routes to airbase, NOT Russian bandit via 'su' substring
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        airbases=(TacticalAirbase(name="Sukhumi-Babushara", coalition=2, x=1000.0, y=0.0, z=0.0),),
        contacts=(
            TacticalContact(name="b1", type_name="Su-27", coalition=1, x=5000.0, y=5000.0, z=0.0),
        ),
    )
    picked = _pick_vector_target(snap, "Sukhumi", 0.0, 0.0)
    assert picked is not None
    assert picked[0] == "Sukhumi-Babushara"
    assert picked[1] == "airbase"

    # Mission brief mentioning '10 nm' without pipe or with pipe does not trigger WVR
    p_brief = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet", session="s1", airborne=True, altitude_agl_ft=8000.0
        ),
        ThreatState(),
        tactical_summary="Mission brief: Fly north for 10 nm to waypoint 1",
    )
    assert p_brief.phase == "cruise_nav"


def test_enabled_sims_gating_ops_tool_and_semantic_step_picker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim_registry, "list_active_sim_controls", lambda *_a, **_k: None)
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: None)
    with pytest.raises(DcsctlError, match="No active simulator session"):
        dcs_tools.browse_command_tree(tmp_path, enabled_sims=("bms",))
    with pytest.raises(DcsctlError, match="No active simulator session"):
        dcs_tools.get_vector(tmp_path, "bandit", enabled_sims=("nuclear_option",))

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
    with pytest.raises(ValueError, match="question or negated"):
        sim_assistant._ops_tool(
            store,
            s_nodir,
            "coach_procedure",
            {"action": "do_it"},
            threading.Event(),
            "c",
            "do not do it",
        )
    with pytest.raises(ValueError, match="question or negated"):
        sim_assistant._ops_tool(
            store,
            s_nodir,
            "highlight_switch",
            {"query": "Master Arm"},
            threading.Event(),
            "c",
            "don't highlight master arm",
        )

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


def test_highlight_trace_tts_sapi_and_solver_runner_edge_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # highlight.auto_box_control does not cache empty load_aircraft_clickable results
    highlight._CLICKABLE_CACHE.clear()
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"phase": "simulation", "multiplayer": "false", "real_time": "1.0"},
    )
    monkeypatch.setattr(
        dcs_runtime,
        "find_install",
        lambda: types.SimpleNamespace(path=str(tmp_path)),
    )
    monkeypatch.setattr(highlight, "load_aircraft_clickable", lambda *_a: ())
    assert highlight.auto_box_control(tmp_path, "FA-18C_hornet", "Master Arm") == ""
    assert (str(tmp_path), "FA-18C_hornet") not in highlight._CLICKABLE_CACHE

    # trace_store._ensure_schema handles duplicate column name and re-raises other OperationalError
    store = ChatStore(tmp_path / "ts")
    trace_store._MIGRATED_DBS.discard(str(store.path))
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

    trace_store._MIGRATED_DBS.discard(str(store.path))

    class _ErrConn(_DupConn):
        def execute(self, sql: str, *a: Any) -> Any:
            if sql.startswith("ALTER TABLE"):
                raise sqlite3.OperationalError("disk I/O error")
            return self._real.execute(sql, *a)

    monkeypatch.setattr(store, "connect", lambda: _ErrConn(orig_connect()))
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        trace_store._ensure_schema(store)
    monkeypatch.setattr(store, "connect", orig_connect)
    trace_store._MIGRATED_DBS.discard(str(store.path))
    assert trace_store.classify_llm_tier("openrouter", "mistralai/mistral-large-123b") == "frontier"

    # SpeechQueue.speak_next aborts if interrupt() increments _gen right after pop
    spoken: list[str] = []
    backend = types.SimpleNamespace(speak=spoken.append, interrupt=lambda: None)
    sq = tts.SpeechQueue(backend=backend)
    sq.enqueue("Stale callout")
    real_lock = sq._lock
    exits = 0

    class _RaceLock:
        def __enter__(self) -> None:
            real_lock.acquire()

        def __exit__(self, *_a: Any) -> None:
            nonlocal exits
            exits += 1
            if exits == 1:
                sq._gen += 1
            real_lock.release()

    sq._lock = _RaceLock()  # type: ignore[assignment]
    assert sq.speak_next() == ""
    assert spoken == []


def test_sapi_close_and_solver_runner_edge_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # PersistentSapiWorker.close closes streams and waits on process
    closed: list[str] = []
    fake_stream = types.SimpleNamespace(
        write=lambda _s: 1,
        flush=lambda: None,
        close=lambda: closed.append("stream"),
    )
    fake_proc = types.SimpleNamespace(
        stdin=fake_stream,
        stdout=fake_stream,
        poll=lambda: None,
        terminate=lambda: closed.append("term"),
        wait=lambda timeout=0.5: closed.append(f"wait:{timeout}"),
    )
    sw = sapi_worker.PersistentSapiWorker()
    sw._proc = fake_proc  # type: ignore[assignment]
    sw.close()
    assert closed == ["stream", "stream", "term", "wait:0.5"]

    # solver_runner: non-Hornet lock state, immediate stop, stop during wait, and post-attempt lock
    assert solver_runner._read_dcs_lock_state(tmp_path, "F-16C_50", "s1") is False
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    stopped = threading.Event()
    stopped.set()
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
    monkeypatch.setattr(flight_engineer, "handle_checklist_tool", lambda *_a: "Executed")
    seq_post = iter([{"LS_LOCK": 0}, {"LS_LOCK": 1}])
    monkeypatch.setattr(
        world_state.get_world_engine(), "read_dcs_bios_values", lambda *_a: next(seq_post)
    )
    stop_wait = threading.Event()
    monkeypatch.setattr(stop_wait, "wait", lambda _t=None: True)
    r_post = solver_runner.run_dcs_radar_grid_lock(
        settings, "FA-18C_hornet", "s1", stop_wait, max_attempts=3
    )
    assert r_post["locked"] is True
    assert r_post["attempts"] == 1


def test_world_state_hud_overlay_and_chat_ui_poll_guards(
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
    monkeypatch.setattr(ctrl, "_box_step", lambda p, _nxt: (ctrl.cancel(p), "")[1])
    assert ctrl.advance(tmp_path) == ""

    ctrl.start(tmp_path, "FA-18C_hornet", "aa_lock", "s1")
    monkeypatch.setattr(
        world_state.get_world_engine(),
        "read_dcs_bios_values",
        lambda *_a: {"MASTER_MODE_AA_LT": 1},
    )
    assert ctrl.poll_progress(tmp_path, FlightContext(aircraft="FA-18C_hornet", session="s1")) == ""

    # HudOverlay: pre-window render guard, missing banner_frame, and persistent history restore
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
