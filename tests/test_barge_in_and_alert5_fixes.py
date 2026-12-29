# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for instant 'Joker' voice barge-in, zero silent queueing, and Alert 5 fixes."""

from __future__ import annotations

import json
import threading
from collections import deque
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    chat_ui,
    dcs_runtime,
    flight_engineer,
    hud_overlay,
    sapi_worker,
    sim_assistant,
    trace_store,
    world_state,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.guided_coach import CoachSession, CoachStep
from dcsctl.core.semantic_guard import check_action_grounding
from dcsctl.core.tactical import TacticalContact, TacticalSnapshot, compute_radar_plan


def test_job_stop_event_and_explicit_queue_and_barge_wake_helpers() -> None:
    app_stop = threading.Event()
    job_stop = chat_ui._JobStopEvent(app_stop)
    assert job_stop.is_set() is False
    assert job_stop.wait(0.01) is False

    job_stop.set()
    assert job_stop.is_set() is True
    assert job_stop.wait(0.05) is True

    job_stop2 = chat_ui._JobStopEvent(app_stop)
    t = threading.Timer(0.02, app_stop.set)
    t.start()
    try:
        assert job_stop2.wait() is True
    finally:
        t.cancel()

    app_stop2 = threading.Event()
    job_stop3 = chat_ui._JobStopEvent(app_stop2)
    t2 = threading.Timer(0.01, job_stop3.set)
    t2.start()
    try:
        assert job_stop3.wait(0.5) is True
    finally:
        t2.cancel()

    assert chat_ui._extract_explicit_queue_cmd("lock next target") is None
    assert chat_ui._extract_explicit_queue_cmd("queue check fuel") == "check fuel"
    assert chat_ui._extract_explicit_queue_cmd("queued, vector to boat") == "vector to boat"
    assert chat_ui._extract_explicit_queue_cmd("queue:") is None

    assert chat_ui._extract_barge_wake("no wake word here") is None
    assert (
        chat_ui._extract_barge_wake("Bandit at 12 miles Joker lock next target")
        == "lock next target"
    )
    assert chat_ui._extract_barge_wake("Joker... hey joker, switch to guns") == "switch to guns"
    assert chat_ui._extract_barge_wake("MiG-29 flanking Joker") == ""


def _make_barge_window(store: ChatStore, chat_id: str) -> Any:
    win: Any = object.__new__(chat_ui.ChatWindow)
    win.store = store
    win.api_key = ""
    win.active = chat_id
    win.chat_ids = [chat_id]
    win.stop = threading.Event()
    win.speech = MagicMock()
    win.hud_overlay = MagicMock()
    win.status = MagicMock()
    win.mailbox = None
    win.progress_message = "Scanning radar"
    win.voice = MagicMock(state="idle")
    win.voice_job = None
    win.tts_job = None
    win.follow_up_until = 0.0
    win.follow_up_since = 0.0
    win._queued_voice = deque([(chat_id, "old queued")])
    win._job_mailboxes = {}
    win._job_cancels = {}
    win._cancelled_jobs = set()
    win._tts_was_speaking = True
    win._tts_echo_until = 999.0
    win._last_status_write_at = 0.0
    win._last_status_state = ("ok", "READY")
    for attr in (
        "_render",
        "_refresh",
        "_publish_hud",
        "_publish_status",
        "_poll_world",
        "_poll_native",
        "_poll_auto_cms",
        "_poll_flight_engineer",
        "_poll_completion",
        "_speak",
        "root",
    ):
        setattr(win, attr, MagicMock())
    return win


def test_barge_in_cancels_inflight_job_and_discards_stale_reply(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "barge")
    c1 = store.new_chat()
    win = _make_barge_window(store, c1)

    old_fut: Future[str] = Future()
    old_stop = chat_ui._JobStopEvent(win.stop)
    win.jobs = [(old_fut, c1, None)]
    win._job_cancels[old_fut] = old_stop
    win._job_mailboxes[old_fut] = None

    new_fut: Future[str] = Future()
    win.pool = MagicMock(submit=MagicMock(return_value=new_fut))
    win._deliver_transcript("switch to guns")
    assert old_stop.is_set() is True
    assert old_fut in win._cancelled_jobs
    assert not win._queued_voice
    win.speech.interrupt.assert_called_with(clear_queue=True)
    assert len(win.jobs) == 2

    assert win._cancel_active_jobs() == 1

    old_fut.set_result("Stale yapping about old bandit")
    win.stop.set()
    win._poll()
    assert old_fut not in win._cancelled_jobs
    assert all(m["role"] != "assistant" for m in store.messages(c1))
    win._speak.assert_not_called()

    win.jobs.clear()
    win._cancelled_jobs.clear()
    win._deliver_transcript("queue check fuel")
    assert store.messages(c1)[-1] == {"role": "user", "text": "check fuel"}


def test_mid_speech_barge_peek_cuts_tts_and_extracts_mid_wake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path / "peek")
    store.save_settings(ChatSettings(voice_tts_mic_click=True))
    win: Any = object.__new__(chat_ui.ChatWindow)
    win.store = store
    win.active = store.new_chat()
    win.stop = threading.Event()
    win.speech = MagicMock()
    win.status = MagicMock()
    win.jobs = []
    win._queued_voice = deque()
    win._job_cancels = {}
    win._cancelled_jobs = set()
    win._barge_job = None
    win._last_barge_peek_at = 0.0
    win._barge_cut_pending = False
    win.follow_up_since = 0.0
    win.follow_up_until = 0.0
    win._publish_status = MagicMock()

    clicks: list[str] = []
    monkeypatch.setattr(sapi_worker, "play_mic_click", lambda kind, **_kw: clicks.append(kind))

    seg = SimpleNamespace(buffer=bytearray(b"\x01\x00" * 9000))
    transcriber = MagicMock(
        transcribe=MagicMock(return_value="Bandit at 12 miles Joker lock next target")
    )
    win.wake = SimpleNamespace(
        segmenter=seg,
        transcriber=transcriber,
        transcribe=lambda _pcm, _m, _fu: ("Bandit at 12 miles Joker lock next target", None),
    )
    peek_fut: Future[str] = Future()
    win.pool = MagicMock(submit=MagicMock(return_value=peek_fut))

    win._poll_barge_peek(10.0, speaking=True)
    assert getattr(win, "_barge_job") is peek_fut  # noqa: B009
    win._poll_barge_peek(10.1, speaking=True)
    assert win.pool.submit.call_count == 1

    peek_fut.set_result("Bandit at 12 miles Joker")
    win._poll_barge_peek(10.2, speaking=True)
    win.speech.interrupt.assert_called_once_with(clear_queue=True)
    assert clicks == ["in"]
    assert win._barge_cut_pending is True
    assert win.follow_up_until > 10.2

    seg.buffer = bytearray(b"\x01\x00" * 10)
    win._poll_barge_peek(11.0, speaking=True)
    assert getattr(win, "_barge_job") is None  # noqa: B009
    win._poll_barge_peek(11.0, speaking=False)
    assert getattr(win, "_barge_job") is None  # noqa: B009

    assert (
        win._peek_barge_text(b"\x00\x00", "base.en") == "Bandit at 12 miles Joker lock next target"
    )
    heard, cmd = win._transcribe_barge_phrase(b"\x00\x00", "base.en", False)
    assert heard == "Bandit at 12 miles Joker lock next target"
    assert cmd == "lock next target"


def test_radar_lock_procedures_never_skip_acquire_and_grounding_allows_info_questions() -> None:
    coach = CoachSession(
        aircraft="FA-18C_hornet",
        procedure_id="lock_next_target",
        title="Hornet TWS Multi-Track & Lock Next Target",
        steps=(
            CoachStep(
                step_index=0,
                title="Acquire Next Bandit (AACQ)",
                instruction="Bump SCS Right",
                command_query="Sensor Control Switch - Right",
                bios_field="LS_LOCK",
                bios_target="1",
            ),
            CoachStep(
                step_index=1,
                title="Master Arm ON",
                instruction="Arm",
                command_query="Master Arm Switch - ARM",
                bios_field="MASTER_ARM_SW",
                bios_target="1",
            ),
        ),
    )
    assert flight_engineer._precheck_step(coach, coach.steps[0], {"LS_LOCK": 1}, None) is None

    aa_coach = coach.model_copy(update={"procedure_id": "aa_lock"})
    assert flight_engineer._precheck_step(aa_coach, coach.steps[0], {"LS_LOCK": 1}, None) is None
    assert (
        flight_engineer._precheck_step(aa_coach, coach.steps[1], {"MASTER_ARM_SW": 1}, None)
        == "Master Arm ON (ok)"
    )

    bfm_coach = coach.model_copy(update={"procedure_id": "bfm_dogfight"})
    assert flight_engineer._precheck_step(bfm_coach, coach.steps[0], {"LS_LOCK": 1}, None) is None

    assert (
        check_action_grounding("what have we locked on?", "Locked onto MiG-29A at 12 nm.", False)
        == ""
    )
    assert (
        check_action_grounding("Have we locked the bandit?", "Bandit locked at 14 nm.", False) == ""
    )
    assert (
        check_action_grounding(
            "why we locked onto a friendly target",
            "Your radar locked onto a friendly F-14.",
            False,
        )
        == ""
    )
    assert check_action_grounding("lock him up", "Radar locked.", False) != ""


def test_compute_radar_plan_prefers_in_gimbal_bandit_over_closer_behind_bandit() -> None:
    # Ownship at (0, 0) heading 000 (North = +x in DCS: atan2(dz, dx)).
    # Bandit A is behind us (South, -x) at 2 NM; Bandit B is straight ahead (+x) at 6 NM.
    snap = TacticalSnapshot(
        session="s1",
        model_time_s=100.0,
        own_coalition=2,
        contacts=(
            TacticalContact(
                name="Behind",
                type_name="MiG-29A",
                coalition=1,
                x=-3704.0,
                y=3000.0,
                z=0.0,
            ),
            TacticalContact(
                name="Ahead",
                type_name="Su-24M",
                coalition=1,
                x=11112.0,
                y=3000.0,
                z=0.0,
            ),
        ),
    )
    plan = compute_radar_plan(snap, 0.0, 0.0, 0.0, 10000.0, target_index=0)
    active = plan["active"]
    assert isinstance(active, dict)
    assert active["name"] == "Ahead"
    assert active["type_name"] == "Su-24M"
    assert plan["need_turn"] == ""


def test_closed_loop_radar_lock_breaks_stale_lock_and_handles_next_target_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cprof = flight_engineer.combat_profile_for("FA-18C_hornet")
    assert cprof is not None
    settings = ChatSettings(dcs_dir=str(tmp_path))
    stop = threading.Event()
    calls: list[str] = []

    def _record_query(_s: Any, _ac: str, _sess: str, q: str, _stop: Any) -> bool:
        calls.append(q)
        return True

    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda *_a, **_k: None)
    monkeypatch.setattr(flight_engineer, "_execute_profile_query", _record_query)
    monkeypatch.setattr(
        flight_engineer,
        "_ensure_bvr_scope",
        lambda *_a, **_k: None,
    )

    plan_wvr: dict[str, object] = {
        "count": 1,
        "active": {"range_nm": 3.5, "rel_deg": 5, "elev_deg": 0.0},
        "recommended_mode": "ACM",
        "elev_pulses": 0,
        "need_turn": "",
    }
    plan_bvr: dict[str, object] = {
        "count": 2,
        "active": {"range_nm": 16.0, "rel_deg": 4, "elev_deg": 0.0},
        "recommended_mode": "TWS",
        "elev_pulses": 0,
        "need_turn": "",
    }

    # 1. aa_lock with stale LS_LOCK==1 breaks lock via Undesignate before re-acquiring WVR VACQ
    aa_coach = CoachSession(
        aircraft="FA-18C_hornet",
        procedure_id="aa_lock",
        title="AA Lock",
        session="s1",
        steps=(),
    )
    monkeypatch.setattr(flight_engineer, "read_aircraft_lock_state", lambda *_a: True)
    monkeypatch.setattr(flight_engineer, "_read_live_stores", lambda *_a: "AIM-9M x2")
    label, _ = flight_engineer._run_closed_loop_radar_lock(
        settings, aa_coach, tmp_path, cprof, stop, initial_plan=plan_wvr
    )
    assert calls[0] == cprof.unlock_query
    assert label == "Vertical VACQ Lock"

    # 2. lock_next_target with LS_LOCK still 1 after Undesignate:
    #    - With AMRAAM (TWS F&F): stays in TWS ("TWS L&S Stepped")
    next_coach = aa_coach.model_copy(update={"procedure_id": "lock_next_target"})
    calls.clear()
    monkeypatch.setattr(flight_engineer, "_read_live_stores", lambda *_a: "AIM-120B x2")
    label_tws, _ = flight_engineer._run_closed_loop_radar_lock(
        settings, next_coach, tmp_path, cprof, stop, initial_plan=plan_bvr
    )
    assert label_tws == "TWS L&S Stepped"
    assert calls == []

    #    - With Sparrow only (no TWS F&F) at BVR range: promotes L&S to STT
    monkeypatch.setattr(flight_engineer, "_read_live_stores", lambda *_a: "AIM-7M x4")
    label_stt, _ = flight_engineer._run_closed_loop_radar_lock(
        settings, next_coach, tmp_path, cprof, stop, initial_plan=plan_bvr
    )
    assert label_stt == "TWS L&S Stepped -> STT"
    assert calls == list(cprof.stt_lock_seq)

    # 3. lock_next_target when Undesignate dropped LS_LOCK to 0 -> runs closed-loop acquisition
    calls.clear()
    monkeypatch.setattr(flight_engineer, "read_aircraft_lock_state", lambda *_a: False)
    label_reacq, _ = flight_engineer._run_closed_loop_radar_lock(
        settings, next_coach, tmp_path, cprof, stop, initial_plan=plan_wvr
    )
    assert label_reacq == "Vertical VACQ Lock"
    assert calls == list(cprof.acm_vert_seq)

    # 4. WVR ACM cell cycling: VACQ->WACQ->HACQ (<=5.5 NM) and WACQ->VACQ->HACQ (>5.5 NM)
    action_acm: dict[str, object] = {"mode": "ACM", "elev_pulses": 0}
    lbls_close = [
        flight_engineer._execute_radar_cell(
            settings,
            aa_coach,
            cprof,
            action_acm,
            stop,
            rng=3.0,
            step_idx=i,
            is_live=False,
            has_tws_ff=False,
        )[0]
        for i in range(3)
    ]
    assert lbls_close == ["Vertical VACQ Lock", "Wide WACQ 10 NM Lock", "Helmet HACQ"]

    lbls_mid = [
        flight_engineer._execute_radar_cell(
            settings,
            aa_coach,
            cprof,
            action_acm,
            stop,
            rng=8.0,
            step_idx=i,
            is_live=False,
            has_tws_ff=False,
        )[0]
        for i in range(3)
    ]
    assert lbls_mid == ["Wide WACQ 10 NM Lock", "Vertical VACQ Lock", "Helmet HACQ"]


def test_hud_isolation_and_clear_on_sim_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dcs_hud = tmp_path / "dcs_hud"
    nuc_hud = tmp_path / "nuc_hud"
    dcs_hud.mkdir()
    nuc_hud.mkdir()
    monkeypatch.setattr(hud_overlay, "nuclear_option_hud_dir", lambda: nuc_hud)

    store = ChatStore(tmp_path / "sim_switch")
    store.save_settings(ChatSettings(enabled_sims=("dcs", "nuclear_option"), hud_banner_ttl_s=120))
    c1 = store.new_chat()
    store.append(c1, "user", "lock bandit")
    win = _make_barge_window(store, c1)
    win.mailbox = SimpleNamespace(folder=dcs_hud)
    win.jobs = []
    win._hud_seq = 0
    win._last_sim_id = "dcs"
    win._last_sim_session = "dcs-1"
    win._last_status_wire = "ok\nREADY"
    win._next_world_sample_at = float("inf")
    win.aircraft_status = MagicMock()
    win._sync_overlay_visibility = MagicMock()
    win.native_chat = c1

    eng = world_state.get_world_engine()
    try:
        # While DCS is active, HUD fan-out targets ONLY DCS, never Nuclear Option
        eng._latest = world_state.WorldSnapshot(
            sim="dcs", aircraft="FA-18C_hornet", session="dcs-1"
        )
        assert win._hud_folders() == (dcs_hud,)
        win._publish_job_hud(store.settings(), "Locked Su-24M", None, False)
        assert (dcs_hud / "hud-banner.txt").is_file()
        assert not (nuc_hud / "hud-banner.txt").exists()

        # Switching to Nuclear Option clears overlay + both HUD folders and rotates chat
        eng._latest = world_state.WorldSnapshot(
            sim="nuclear_option", aircraft="Compass", session="no-live"
        )
        assert win._hud_folders() == (nuc_hud,)
        wf: Future[tuple[world_state.WorldSnapshot | None, str]] = Future()
        wf.set_result((eng._latest, "Nuclear Option: Compass"))
        win.world_job = wf
        chat_ui.ChatWindow._poll_world(win, store.settings())
        win.hud_overlay.clear_banner.assert_called_once()
        assert not (dcs_hud / "hud-history.txt").exists()
        assert win.active != c1
        assert win._last_sim_id == "nuclear_option"
        assert win._last_sim_session == "no-live"
    finally:
        world_state.reset_world_engine()


def test_full_sft_turn_trajectory_logging_multi_step_cancel_and_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path / "traj_store")
    store.save_settings(ChatSettings(local_interpreter="none", cloud_model="openai/gpt-4.1-mini"))
    cid = store.new_chat()

    responses = iter(
        [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "list_workflows",
                            "arguments": '{"aircraft": "F-15C"}',
                        },
                    }
                ],
            },
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "answer",
                            "arguments": '{"message": "Workflows checked for F-15C."}',
                        },
                    }
                ],
            },
        ]
    )

    def _fake_complete(
        _model: str,
        _key: str,
        _msgs: list[dict[str, Any]],
        _local: bool = False,
        _tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        sim_assistant._LAST_USAGE.value = {"prompt_tokens": 120, "completion_tokens": 18}
        return next(responses)

    monkeypatch.setattr(sim_assistant, "_complete", _fake_complete)
    out = sim_assistant.reply(
        store, cid, "list workflows sk-or-v1-secret999999", "k", threading.Event()
    )
    assert out == "Workflows checked for F-15C."

    traj_files = list((store.path.parent / "trajectories").glob("turns-*.jsonl"))
    assert len(traj_files) == 1
    raw_lines = traj_files[0].read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 1
    assert "sk-or-v1-secret999999" not in raw_lines[0]
    assert "[REDACTED_KEY]" in raw_lines[0]

    rec = json.loads(raw_lines[0])
    assert rec["schema_version"] == 1
    assert rec["status"] == "ok"
    assert rec["outcome"] == "ok"
    assert rec["reply"] == "Workflows checked for F-15C."
    assert len(rec["tools"]) == len(sim_assistant.schemas())
    assert "list_workflows" in rec["tools_offered"]
    assert len(rec["steps"]) == 2
    assert rec["steps"][0]["provider"] == "openrouter"
    assert rec["steps"][0]["model"] == "openai/gpt-4.1-mini"
    assert rec["steps"][0]["usage"] == {"prompt_tokens": 120, "completion_tokens": 18}
    assert "list_workflows" in rec["steps"][0]["tools_shown"]
    assert rec["steps"][0]["tool_calls"][0]["name"] == "list_workflows"
    assert rec["steps"][0]["tool_calls"][0]["arguments"] == {"aircraft": "F-15C"}
    assert rec["steps"][0]["tool_calls"][0]["result"]["total"] >= 8
    assert rec["steps"][1]["tool_calls"][0]["name"] == "answer"
    assert rec["steps"][1]["tool_calls"][0]["final_reply"] == "Workflows checked for F-15C."
    assert len(rec["steps"][1]["messages_sent"]) > len(rec["steps"][0]["messages_sent"])
    assert any(m.get("role") == "tool" for m in rec["messages"])

    # Bad JSON arguments in _run_turn_calls falls back cleanly to raw string
    bad_calls: list[dict[str, Any]] = []
    sim_assistant._run_turn_calls(
        store,
        store.settings(),
        [{"id": "c_bad", "type": "function", "function": {"name": "answer", "arguments": "{bad"}}],
        "k",
        False,
        {},
        threading.Event(),
        "hi",
        False,
        cid,
        [],
        [],
        None,
        bad_calls,
    )
    assert bad_calls[0]["arguments"] == "{bad"

    # step_calls=None branch + _skip_candidate jester & out-of-phase branches
    sim_assistant._run_turn_calls(
        store,
        store.settings(),
        [
            {
                "id": "c_none",
                "type": "function",
                "function": {"name": "answer", "arguments": '{"message": "ok"}'},
            }
        ],
        "k",
        False,
        {},
        threading.Event(),
        "hi",
        False,
        cid,
        [],
        [],
        None,
        None,
    )
    assert sim_assistant._skip_candidate(
        "jester break lock", "F-14B", "Jester Break", "jester", True
    )
    assert sim_assistant._skip_candidate(
        "lock bandit", "FA-18C_hornet", "Landing Gear Handle", "bind", False, phase="bvr_combat"
    )

    # Cancelled turn still logs trajectory with status='cancelled'
    ev = threading.Event()
    ev.set()
    with pytest.raises(InterruptedError):
        sim_assistant.reply(store, cid, "check fuel", "k", ev)
    rec2 = json.loads(traj_files[0].read_text(encoding="utf-8").splitlines()[-1])
    assert rec2["status"] == "cancelled"

    # OSError during trajectory write returns None cleanly without raising
    monkeypatch.setattr(
        Path, "mkdir", lambda *_a, **_k: (_ for _ in ()).throw(OSError("disk full"))
    )
    assert trace_store.record_turn_trajectory(store, {"reply": "ok"}) is None
