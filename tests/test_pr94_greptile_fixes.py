# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests covering every Greptile PR #94 finding (#1-#36) and 100% branch coverage."""

from __future__ import annotations

import json
import subprocess
import threading
import time
import types
import wave
from collections import deque
from concurrent.futures import Future
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    chat_backend,
    chat_ui,
    dcs_runtime,
    dcs_tools,
    highlight,
    hud_overlay,
    sapi_worker,
    sim_assistant,
    sim_registry,
    trace_store,
    tts,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.assists import checklist_runner, solver_runner
from dcsctl.core.assists import FlightContext, ThreatState
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.flight_phase import (
    PhaseAssessment,
    TelemetrySample,
    TrendSummary,
    classify_flight_phase,
    format_world_context,
    summarize_telemetry_trends,
)
from dcsctl.core.guided_coach import CoachSession, CoachStep
from dcsctl.core.routing_gate import RouteContext, decide_route
from dcsctl.core.solvers import WaypointTarget
from dcsctl.core.tactical import (
    TacticalAirbase,
    TacticalContact,
    TacticalSnapshot,
    compute_vector,
    format_awacs_call,
)
from dcsctl.core.voice import clean_transcript
from dcsctl.sims.bms import BmsFlightData, BmsIntellivibeData, BmsSimPlugin


def test_greptile_core_flight_phase_tactical_routing_and_voice() -> None:
    # #10: Airfield parking near a friendly carrier (>220m) does NOT trigger CARRIER_DECK.
    near_airfield = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=False,
            carrier_deck="CVN-74, dist 1850m, HDG 000, 15 kt",
        ),
        ThreatState(),
    )
    assert near_airfield.phase == "cold_parking"
    assert near_airfield.carrier_present is True
    on_deck = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=False,
            carrier_deck="CVN-74, dist 42m, fwd +61m/right +18m, 25 kt",
        ),
        ThreatState(),
    )
    assert on_deck.phase == "carrier_deck"

    # #11: Missing IAS/AGL/pitch endpoints yield None deltas and omit false +0 trends.
    s1 = TelemetrySample(
        timestamp_s=1.0, context=FlightContext(airborne=True), threat=ThreatState()
    )
    s2 = TelemetrySample(
        timestamp_s=5.0, context=FlightContext(airborne=True), threat=ThreatState()
    )
    tr = summarize_telemetry_trends((s1, s2))
    assert tr.ias_delta_kt is None
    assert tr.agl_delta_ft is None
    assert tr.pitch_delta_deg is None
    ctx_txt = format_world_context(
        PhaseAssessment(phase="cruise_nav", summary="Flight phase: CRUISE_NAV.", guidance="Nav."),
        tr,
    )
    assert "Trend (" not in ctx_txt
    pitch_only = format_world_context(
        PhaseAssessment(phase="cruise_nav", summary="Flight phase: CRUISE_NAV.", guidance="Nav."),
        TrendSummary(window_s=4.0, sample_count=2, pitch_deg=5.0),
    )
    assert "pitch 5 deg" in pitch_only
    assert "IAS" not in pitch_only

    # #23: Carrier vector request never returns a land runway when no carrier exists.
    land_only = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        airbases=(TacticalAirbase(name="Batumi", coalition=2, x=500.0, y=0.0, z=0.0),),
    )
    assert compute_vector(land_only, "carrier", 0.0, 0.0, 0.0)["found"] is False
    assert compute_vector(land_only, "home", 0.0, 0.0, 0.0)["found"] is True

    # #34: Ground-only hostiles in picture mode are clearly labeled SAM/Ground, never Alpha/Bravo.
    sam_only = (
        TacticalContact(
            name="sa10", type_name="S-300PS 5P85C ln", coalition=1, x=9260.0, y=10.0, z=0.0
        ),
    )
    pic = format_awacs_call("picture", sam_only, (), 2, 0.0, 0.0, 0.0)
    assert "no airborne bandits. SAM/Ground (AVOID):" in pic
    assert "Alpha" not in pic

    # #27: Negated questions do NOT start checklists via local coach shortcut.
    rc = RouteContext(aircraft="FA-18C_hornet", candidates=("- d1: Battery",))
    dec = decide_route("How do I not start the cold start checklist?", True, True, rc)
    assert dec.target == "cloud"
    assert dec.local_mode == "none"

    # #28: "labels gone" is never rewritten into "labels on".
    assert clean_transcript("labels gone") == "labels gone"
    assert clean_transcript("label's gone") == "label's gone"


def test_greptile_dcs_tools_browse_and_sim_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #3: Failed command lookup after identity() succeeds raises error instead of empty live ok.
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-16C_50", "session": "s1"})
    monkeypatch.setattr(
        dcs_tools, "commands", lambda _p, _ac: (_ for _ in ()).throw(DcsctlError("catalog broken"))
    )
    with pytest.raises(DcsctlError, match="catalog broken"):
        dcs_tools.browse_command_tree(tmp_path, enabled_sims=("dcs",))

    # #31: browse_command_tree reports true total matching controls in branch even when capped.
    many_tools = [
        types.SimpleNamespace(
            label=f"Radar Mode {i}",
            category="Sensors",
            interface="bind",
            identifier=f"d{i}",
            value_schema="",
            unavailable="",
            source="native",
        )
        for i in range(12)
    ]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: many_tools)
    monkeypatch.setattr(dcs_tools, "load_keybind_map", lambda _p, _ac: {})
    monkeypatch.setattr(
        dcs_tools,
        "describe",
        lambda t, _k: {"id": t.identifier, "label": t.label, "category": t.category},
    )
    res_cap = dcs_tools.browse_command_tree(tmp_path, branch="bvr_radar", limit=3)
    assert len(res_cap["commands"]) == 3
    assert res_cap["total"] == 12

    # #4: Open BMS at menu does NOT block active Nuclear Option aircraft lookup.
    bms_menu = types.SimpleNamespace(
        sim_id="bms",
        display_name="Falcon BMS",
        read_state=lambda: None,
        is_running=lambda: True,
        list_controls=lambda *_a, **_k: [],
    )
    no_live = types.SimpleNamespace(
        sim_id="nuclear_option",
        display_name="Nuclear Option",
        read_state=lambda: (
            FlightContext(sim="nuclear_option", aircraft="T/A-30 Compass", session="no-1"),
            ThreatState(),
        ),
        is_running=lambda: True,
        list_controls=lambda *_a, **_k: [
            types.SimpleNamespace(
                control_id="nuclear_option:gear",
                label="Landing Gear",
                category="Flight",
                interface="keybind",
                bindings=("G",),
                unavailable="",
            )
        ],
    )
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda sid: bms_menu if sid == "bms" else (no_live if sid == "nuclear_option" else None),
    )
    got_no = sim_registry.list_active_sim_controls(
        ("dcs", "bms", "nuclear_option"), "", 10, aircraft="T/A-30 Compass"
    )
    assert got_no is not None
    assert got_no["sim"] == "nuclear_option"
    assert (
        sim_registry.list_active_sim_controls(("bms", "nuclear_option"), "", 10, aircraft="F-15C")
        is None
    )
    assert (
        sim_registry.list_active_sim_controls(("bms",), "", 10, aircraft="Falcon BMS") is not None
    )
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: None)
    assert sim_registry.list_active_sim_controls(("bms",), "") is None


def test_greptile_dcs_vector_and_bms_contacts_and_steerpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #6: get_vector omits alt_delta_ft when ownship MSL is missing (does not subtract AGL).
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        contacts=(
            TacticalContact(
                name="b1", type_name="MiG-29A", coalition=1, x=18520.0, y=3048.0, z=0.0
            ),
        ),
    )
    monkeypatch.setattr(
        dcs_tools,
        "_dcs_tactical_ownship",
        lambda _p: (snap, {"altitude_agl_m": 100.0, "ias_mps": 200.0}, 0.0, 0.0, 0.0),
    )
    vec_no_msl = dcs_tools.get_vector(tmp_path, "bandit", enabled_sims=("dcs",))
    assert vec_no_msl["altitude_ft"] == 10000
    assert vec_no_msl["alt_delta_ft"] is None

    # #7 & #22: BMS rwr_count, tactical_brief contact count, and active_vector target guards.
    fd = BmsFlightData()
    fd.RwrObjectCount = 2
    fd.bearing[0] = 0.5
    fd.bearing[1] = 1.5
    fd.RWRsymbol[0] = 29
    fd.RWRsymbol[1] = 10
    fd.distanceToBeacon = 15.0
    fd.bearingToBeacon = 90.0
    fd.kias = 300.0
    iv = BmsIntellivibeData()
    iv.In3D = True
    plug_live = BmsSimPlugin(
        reader=lambda name, _sz: bytes(fd) if name == "FalconSharedMemoryArea" else bytes(iv)
    )
    assert plug_live.rwr_count() == 2
    assert BmsSimPlugin(reader=lambda *_a: None).rwr_count() == 0
    assert plug_live.active_vector("bullseye")["found"] is False
    assert plug_live.active_vector("wp 3")["found"] is False
    assert plug_live.active_vector("steerpoint")["found"] is True

    fd_clear = BmsFlightData()
    fd_clear.distanceToBeacon = 0.0
    plug_clear = BmsSimPlugin(
        reader=lambda name, _sz: bytes(fd_clear) if name == "FalconSharedMemoryArea" else bytes(iv)
    )
    assert plug_clear.active_vector("bandit")["found"] is False
    assert plug_clear.active_vector("steerpoint")["found"] is False

    monkeypatch.setattr(
        dcs_tools, "_dcs_tactical_ownship", lambda _p: (_ for _ in ()).throw(DcsctlError("off"))
    )
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: plug_live)
    assert (
        dcs_tools.tactical_brief(tmp_path, "picture", enabled_sims=("dcs", "bms"))["contacts"] == 2
    )
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda _s: types.SimpleNamespace(
            rwr_picture=lambda: "MiG-29 (LOCK): 12 o'clock; SA-10 (SEARCH): 3 o'clock"
        ),
    )
    assert dcs_tools.tactical_brief(tmp_path, "picture", enabled_sims=("bms",))["contacts"] == 2


def test_greptile_sim_assistant_chat_backend_and_highlight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #8: Flight phase guidance prose does NOT count as observed live gear telemetry.
    sys_no_gear = (
        "Flight state: AIRBORNE, 220 kt IAS.\n"
        "Flight phase: TAKEOFF_CLIMB. Takeoff/climb: positive rate -> gear up, flaps auto/up."
    )
    assert sim_assistant._context_observed_live(sys_no_gear, "is my gear down?") is False
    assert (
        sim_assistant._context_observed_live(
            "Flight state: AIRBORNE, gear UP.\nFlight phase: TAKEOFF_CLIMB.", "is my gear up?"
        )
        is True
    )

    # #12: Local get_vector miss preserves prior tool output (including waypoints) for cloud.
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.save_settings(ChatSettings(local_interpreter="lfm", dcs_dir=str(tmp_path)))
    monkeypatch.setattr(
        sim_assistant,
        "_request_context",
        lambda *_a: (
            "Live aircraft: FA-18C_hornet (session s1).\nFlight state: AIRBORNE.",
            sim_assistant.schemas(),
        ),
    )
    monkeypatch.setattr(
        sim_assistant,
        "_search_or_call",
        lambda *_a: {
            "found": False,
            "summary": "No matching vector target 'wp 9'.",
            "waypoints": ["WP1", "IP", "ST"],
        },
    )
    cloud_msgs: list[list[dict[str, Any]]] = []
    responses: list[dict[str, Any]] = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "get_vector",
                        "arguments": json.dumps({"target": "wp 9"}),
                    },
                }
            ],
        },
        {"content": "Available waypoints are WP1, IP, and ST."},
    ]
    call_iter = iter(responses)

    def _fake_complete(
        _m: str, _k: str, msgs: list[dict[str, Any]], is_local: bool, _t: Any
    ) -> dict[str, Any]:
        if not is_local:
            cloud_msgs.append(list(msgs))
        return next(call_iter)

    monkeypatch.setattr(sim_assistant, "_complete", _fake_complete)
    from dcsctl.core.routing_gate import (  # noqa: PLC0415
        RouteDecision,
        RouteTurnFlowResult,
        filter_tools_for_route,
    )

    monkeypatch.setattr(
        sim_assistant,
        "route_turn_flow",
        lambda _u, _le, _cc, _sys, ts: RouteTurnFlowResult(
            decision=(
                d := RouteDecision(
                    target="local",
                    local_mode="vector",
                    reason="forced_local_vec",
                    shortcut_hint="wp9",
                    allowed_tools=("get_vector", "escalate"),
                )
            ),
            local_system="Vector local prompt",
            local_tools=filter_tools_for_route(d, ts),
        ),
    )
    ans = sim_assistant.reply(store, chat, "vector to wp 9", "sk-test", threading.Event())
    assert "WP1" in ans
    assert cloud_msgs
    joined_cloud = "\n".join(str(m.get("content", "")) for m in cloud_msgs[0])
    assert "Prior local tool:" in joined_cloud
    assert "WP1" in joined_cloud

    # #13: chat_backend.respond preserves interior [Debug] lines and relay [Debug] lines.
    store_rel = ChatStore(tmp_path / "rel")
    store_rel.save_settings(ChatSettings(router="relay"))
    monkeypatch.setattr(
        chat_backend, "_relay_reply", lambda *_a: "Log excerpt:\n[Debug] internal line\nDone."
    )
    rel_out = chat_backend.respond(store_rel, store_rel.new_chat(), "show log", threading.Event())
    assert "[Debug] internal line" in rel_out
    store_asst = ChatStore(tmp_path / "asst")
    monkeypatch.setattr(
        sim_assistant,
        "reply",
        lambda *_a, **_k: "First line\n[Debug] inside code\nEnd line\n[Debug] echoed footer",
    )
    asst_out = chat_backend.respond(store_asst, store_asst.new_chat(), "explain", threading.Event())
    assert "[Debug] inside code" in asst_out
    assert "[Debug] echoed footer" not in asst_out

    # #5: auto_box_control cache key includes Saved Games profile path.
    highlight._CLICKABLE_CACHE.clear()
    p1, p2 = tmp_path / "prof1", tmp_path / "prof2"
    p1.mkdir()
    p2.mkdir()
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {"phase": "simulation", "multiplayer": "false", "real_time": "1.0"},
    )
    monkeypatch.setattr(
        dcs_runtime, "find_install", lambda: types.SimpleNamespace(path=str(tmp_path))
    )
    sw1 = types.SimpleNamespace(element_name="PNT_P1", hint="Master Arm", device_id=1, command_id=1)
    sw2 = types.SimpleNamespace(element_name="PNT_P2", hint="Master Arm", device_id=1, command_id=1)
    monkeypatch.setattr(
        highlight, "load_aircraft_clickable", lambda _i, _a, prof: (sw1,) if prof == p1 else (sw2,)
    )
    monkeypatch.setattr(
        highlight, "find_clickable_switch", lambda sws, _l, limit=1: list(sws[:limit])
    )
    sent_els: list[str] = []

    def _rec_hl(_p: Path, _hid: int, el: str) -> int:
        sent_els.append(el)
        return 1

    monkeypatch.setattr(highlight, "send_highlight", _rec_hl)
    assert highlight.auto_box_control(p1, "FA-18C_hornet", "Master Arm") == "PNT_P1"
    assert highlight.auto_box_control(p2, "FA-18C_hornet", "Master Arm") == "PNT_P2"
    assert sent_els == ["PNT_P1", "PNT_P2"]


def test_greptile_trace_store_archive_and_per_turn_offload(tmp_path: Path) -> None:
    # #21: 1 local + 1 cloud fallback in same turn_id yields 0.0% offload (not 50%).
    store = ChatStore(tmp_path)
    trace_store.record_llm_usage(store, "lfm", "lfm", {"prompt_tokens": 200}, turn_id="t1")
    trace_store.record_llm_usage(
        store,
        "openrouter",
        "openai/gpt-4.1-mini",
        {"prompt_tokens": 1000, "cost": 0.001},
        escalated=True,
        turn_id="t1",
    )
    assert trace_store.usage_summary(store)["offload_pct"] == 0.0
    trace_store.record_llm_usage(store, "lfm", "lfm", {"prompt_tokens": 150}, turn_id="t2")
    assert trace_store.usage_summary(store)["offload_pct"] == 50.0

    # #9: Pruning >5,000 rows archives lifetime spend/tokens/calls without dropping totals.
    store_big = ChatStore(tmp_path / "big")
    trace_store._ensure_schema(store_big)
    cols = (
        "provider, model, prompt_tokens, completion_tokens, cost_usd, created, tier, "
        "route_reason, local_mode, aircraft, sim, utterance_key, escalated, turn_id"
    )
    with store_big.connect() as db:
        db.executemany(
            f"INSERT INTO llm_usage({cols}) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    "openrouter",
                    "openai/gpt-4.1-mini",
                    10,
                    5,
                    0.01,
                    1.0,
                    "cloud_mini",
                    "",
                    "",
                    "",
                    "",
                    "",
                    1,
                    "",
                ),
                ("zero_llm", "slash", 0, 0, 0.0, 1.0, "zero_llm", "", "", "", "", "", 0, ""),
            ]
            + [
                ("lfm", "lfm", 1, 0, 0.0, 2.0, "local_lfm", "", "", "", "", "", 0, "")
                for _ in range(5000)
            ],
        )
    trace_store.record_llm_usage(store_big, "lfm", "lfm", {"prompt_tokens": 1})
    u_big = trace_store.usage_summary(store_big)
    assert u_big["cloud_mini_calls"] == 1
    assert u_big["zero_llm_calls"] == 1
    assert u_big["cost_usd"] == pytest.approx(0.01, abs=1e-6)
    assert u_big["total_calls"] == 5002


def test_greptile_flight_engineer_world_state_and_solver_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_state.reset_coach_controller()
    world_state.reset_world_engine()
    settings = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    stop = threading.Event()
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a, **_k: 1)
    monkeypatch.setattr(highlight, "auto_box_control", lambda *_a, **_k: "")

    # #14: Required missing control raises DcsctlError instead of completing silently.
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: [])
    req_coach = CoachSession(
        procedure_id="takeoff",
        title="Req",
        aircraft="FA-18C_hornet",
        session="s1",
        mode="auto",
        steps=(
            CoachStep(step_index=0, title="MissingReq", instruction="x", command_query="NoSwitch"),
        ),
    )
    with pytest.raises(DcsctlError, match="Could not find installed control"):
        checklist_runner.execute_checklist_auto(settings, req_coach, stop)

    # #15 & #16: Live context refreshes mid-checklist AND completed steps persist on retry.
    tools_ok = [
        types.SimpleNamespace(
            label="Step One Switch", category="A", interface="bind", unavailable=""
        ),
        types.SimpleNamespace(
            label="Landing Gear Up", category="G", interface="bind", unavailable=""
        ),
    ]
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _ac: tools_ok)
    monkeypatch.setattr(dcs_tools, "command_id", lambda t: f"id:{t.label}")
    exec_calls: list[str] = []
    fail_second = [True]

    def _exec(_s: Any, cid: str, *_a: Any) -> str:
        if cid == "id:Landing Gear Up" and fail_second[0]:
            fail_second[0] = False
            raise DcsctlError("temporary busy")
        exec_calls.append(cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", _exec)
    ctxs = iter(
        [
            FlightContext(sim="dcs", aircraft="FA-18C_hornet", session="s1", airborne=False),
            FlightContext(
                sim="dcs", aircraft="FA-18C_hornet", session="s1", airborne=True, gear_down=True
            ),
            FlightContext(
                sim="dcs", aircraft="FA-18C_hornet", session="s1", airborne=True, gear_down=True
            ),
        ]
    )
    monkeypatch.setattr(checklist_runner, "_resolve_checklist_context", lambda *_a: next(ctxs))
    ctrl = world_state.get_coach_controller()
    sess_2 = CoachSession(
        procedure_id="takeoff",
        title="Takeoff",
        aircraft="FA-18C_hornet",
        session="s1",
        mode="coach",
        steps=(
            CoachStep(
                step_index=0, title="Step One", instruction="1", command_query="Step One Switch"
            ),
            CoachStep(
                step_index=1,
                title="Gear Up",
                instruction="2",
                command_query="Landing Gear Up",
                flight_check="gear_up",
            ),
        ),
    )
    ctrl._session = sess_2
    with pytest.raises(DcsctlError, match="temporary busy"):
        checklist_runner.execute_checklist_auto(settings, sess_2, stop, clear_coach=True)
    resumed = ctrl.active()
    assert resumed is not None
    assert resumed.current_index == 1
    out_retry = checklist_runner.execute_checklist_auto(settings, resumed, stop, clear_coach=True)
    assert "Gear Up" in out_retry
    assert exec_calls == ["id:Step One Switch", "id:Landing Gear Up"]
    ctrl.advance_to(sess_2, 1)

    # #19: Offline-started checklist cancels when different aircraft telemetry arrives.
    ctrl._session = CoachSession(
        procedure_id="cold_start",
        title="F16",
        aircraft="F-16C_50",
        session="",
        mode="coach",
        steps=(CoachStep(step_index=0, title="Air", instruction="x", flight_check="airborne"),),
    )
    assert (
        ctrl.poll_progress(
            tmp_path,
            FlightContext(sim="dcs", aircraft="FA-18C_hornet", session="s2", airborne=True),
        )
        == ""
    )
    assert ctrl.active() is None

    # #29 & #30: solver_runner rejects missing steering axes and missing position/IAS/heading.
    monkeypatch.setattr(
        solver_runner,
        "resolve_dcs_axes",
        lambda _p, _ac: solver_runner.DcsAxisMap(roll_id="", pitch_id="p"),
    )
    with pytest.raises(DcsctlError, match="steering axes"):
        solver_runner.run_dcs_waypoint_loop(
            settings, "FA-18C_hornet", "s1", WaypointTarget(), stop, ticks=1
        )
    monkeypatch.setattr(
        solver_runner,
        "resolve_dcs_axes",
        lambda _p, _ac: solver_runner.DcsAxisMap(roll_id="r", pitch_id="p"),
    )
    monkeypatch.setattr(
        dcs_runtime, "bridge_status", lambda _p: {"aircraft": "FA-18C_hornet", "session": "s1"}
    )
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a: "ok")
    with pytest.raises(DcsctlError, match=r"position\.x, position\.z, ias, heading"):
        solver_runner.run_dcs_waypoint_loop(
            settings, "FA-18C_hornet", "s1", WaypointTarget(), stop, ticks=1
        )


def test_greptile_sapi_worker_and_platform_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #24: Default sapi_female selects Kokoro on non-Windows so Linux/macOS is not silent.
    monkeypatch.setattr("sys.platform", "linux")
    sf_linux = tts.create_speech_backend("sapi_female", radio_effect=True, model_dir=tmp_path)
    assert isinstance(sf_linux, tts.KokoroBackend)
    assert sf_linux.voice == "af_heart"

    # #17 & #25: sapi_worker.cancel works even when _speaking_direct=False; close never deadlocks.
    w = sapi_worker.PersistentSapiWorker()
    writes: list[str] = []
    terminated = [False]
    fake_proc = types.SimpleNamespace(
        poll=lambda: None,
        stdin=types.SimpleNamespace(write=writes.append, flush=lambda: None, close=lambda: None),
        stdout=types.SimpleNamespace(close=lambda: None),
        terminate=lambda: terminated.__setitem__(0, True),
        wait=lambda timeout=0.5: 0,
    )
    w._proc = fake_proc  # type: ignore[assignment]
    w._speaking_direct = False
    w.cancel()
    assert writes == ["CANCEL\n"]

    lock_held = threading.Event()
    release_lock = threading.Event()

    def _hold() -> None:
        with w._lock:
            lock_held.set()
            release_lock.wait(2.0)

    t = threading.Thread(target=_hold)
    t.start()
    lock_held.wait(1.0)
    w.cancel()
    w.close()
    release_lock.set()
    t.join(1.0)
    assert terminated[0] is True


def test_greptile_interruptible_legacy_powershell_tts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # #18: Interruptible legacy PowerShell TTS via Popen (pre-cancel, mid-poll cancel, timeout).
    ev_pre = threading.Event()
    ev_pre.set()
    assert tts._run_powershell("exit 0", {}, ev_pre) is False
    term_hits: list[str] = []

    class _SlowProc:
        def __init__(self, fail_term: bool = False) -> None:
            self.returncode: int | None = None
            self._fail_term = fail_term

        def poll(self) -> int | None:
            return self.returncode

        def terminate(self) -> None:
            term_hits.append("term")
            if self._fail_term:
                raise OSError("already dead")
            self.returncode = -1

    ev_mid = threading.Event()
    procs_box: list[Any] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: _SlowProc())

    def _trigger_cancel() -> None:
        time.sleep(0.03)
        ev_mid.set()

    ct = threading.Thread(target=_trigger_cancel)
    ct.start()
    assert tts._run_powershell("sleep", {}, ev_mid, procs_box) is False
    ct.join(1.0)
    assert "term" in term_hits
    assert procs_box == []

    mono_vals = iter([0.0, 0.01, 20.0])
    monkeypatch.setattr(time, "monotonic", lambda: next(mono_vals))
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: _SlowProc())
    assert tts._run_powershell("sleep", {}) is False

    wb = tts.WindowsSapiBackend(female=False, radio_effect=True)
    wb._ps_procs.append(_SlowProc(fail_term=True))
    wb.interrupt()
    assert wb._cancel.is_set()

    # Cancel arriving after WAV synthesis & during DSP skips _PLAY_WAV_SCRIPT cleanly.
    monkeypatch.setattr("sys.platform", "win32")
    wb2 = tts.WindowsSapiBackend(female=False, radio_effect=True)
    wb2._cancel_armed.set()
    play_scripts: list[str] = []

    def _ps_write_wav(sc: str, env: dict[str, str], *_a: Any) -> bool:
        play_scripts.append(sc)
        if "SetOutputToWaveFile" in sc:
            with wave.open(env["DCSCTL_TTS_WAV"], "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b"\x00\x00" * 10)
        return True

    def _dsp_then_cancel(raw: bytes, *_a: Any, **_k: Any) -> bytes:
        wb2._cancel.set()
        return raw

    monkeypatch.setattr(tts, "_run_powershell", _ps_write_wav)
    monkeypatch.setattr(tts, "apply_radio_filter_pcm", _dsp_then_cancel)
    wb2.speak("hello")
    assert len(play_scripts) == 1


def test_greptile_hud_history_file_and_append(tmp_path: Path) -> None:
    # #35: hud_overlay._update_history_file + append_hud_history branches
    hud_dir = tmp_path / "hud"
    hud_overlay._PERSISTENT_HISTORY.clear()
    hud_overlay.write_hud_files((hud_dir,), banner_wire="short")
    hud_overlay.write_hud_files((hud_dir,), banner_wire="1-1\nbad\nok\nJ\nbody")
    hud_overlay.write_hud_files((hud_dir,), banner_wire="1-2\n15\nok\nJ\ntransient")
    hud_overlay.write_hud_files((hud_dir,), banner_wire="1-3\n120\nok\nJ\nfirst")
    hud_overlay.write_hud_files((hud_dir,), banner_wire="1-3\n120\nok\nJ\nfirst")
    hud_overlay.append_hud_history((hud_dir,), "1-4\n120\nok\nJ\nsecond")
    hist = (hud_dir / "hud-history.txt").read_text(encoding="utf-8")
    assert "first" in hist
    assert "second" in hist
    hud_overlay.write_hud_files((hud_dir,), banner_wire="1-5\n0\nok\nJ\n")
    assert not (hud_dir / "hud-history.txt").exists()


def test_greptile_chat_ui_voice_queue_and_native_hud_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #20, #32, #33: chat_ui _native_hud_active, voice queue overflow, and chat-targeted drain
    store = ChatStore(tmp_path / "ui")
    c1 = store.new_chat()
    c2 = store.new_chat()
    win = object.__new__(chat_ui.ChatWindow)
    win.store = store
    win.active = c1
    win.chat_ids = [c1, c2]
    win.jobs = [(Future(), c1, None)]
    win._queued_voice = deque()
    win.status = MagicMock()
    win.voice = MagicMock(state="idle")
    win.voice_job = None
    win.tts_job = None
    win.follow_up_until = 0.0
    win.hud_overlay = MagicMock()
    win.mailbox = None
    win._publish_hud = lambda *_a, **_k: None  # type: ignore[method-assign]
    win._publish_status = lambda *_a, **_k: None  # type: ignore[method-assign]
    submitted: list[tuple[str, str]] = []
    win._submit = lambda cid, txt, *_a: submitted.append((cid, txt))  # type: ignore[method-assign]

    # #33: explicit 'queue ...' commands queue up to 2; plain commands preempt immediately
    win._deliver_transcript("queue cmd one")
    win._deliver_transcript("queue cmd two")
    win._deliver_transcript("queue cmd three")
    assert "dropped 'cmd one'" in win.status.set.call_args.args[0]
    assert list(win._queued_voice) == [(c1, "cmd two"), (c1, "cmd three")]

    # Non-queued command preempts immediately (clears queue & submits without waiting)
    win._cancelled_jobs = set()
    win._job_cancels = {}
    win._deliver_transcript("switch to sidewinder")
    assert not win._queued_voice
    assert submitted[-1] == (c1, "switch to sidewinder")
    submitted.clear()

    # #20: switching to c2 still drains queued command to c1; deleted chat entry is dropped
    win.active = c2
    win.jobs.clear()
    win._queued_voice = deque([("deleted-chat", "ghost cmd"), (c1, "real cmd")])
    win._drain_queued_voice_and_status(store.settings())
    assert submitted == [(c1, "real cmd")]

    # #32: _native_hud_active checks chat hook file for DCS, True for Nuclear Option, False for BMS
    dcs_prof = tmp_path / "dcs_prof"
    dcs_prof.mkdir()
    store.save_settings(ChatSettings(dcs_dir=str(dcs_prof)))
    eng = world_state.get_world_engine()
    monkeypatch.setattr(
        eng, "latest", lambda: world_state.WorldSnapshot(sim="nuclear_option", session="no-1")
    )
    assert win._native_hud_active() is True
    monkeypatch.setattr(
        eng, "latest", lambda: world_state.WorldSnapshot(sim="bms", session="bms-1")
    )
    assert win._native_hud_active() is False
    monkeypatch.setattr(
        eng, "latest", lambda: world_state.WorldSnapshot(sim="dcs", session="dcs-1")
    )
    assert win._native_hud_active() is False
    hook_file = dcs_prof / "Scripts" / "Hooks" / "dcsctl-chat-hook.lua"
    hook_file.parent.mkdir(parents=True)
    hook_file.write_text("-- hook", encoding="utf-8")
    assert win._native_hud_active() is True
