# SPDX-License-Identifier: GPL-3.0-or-later
"""Comprehensive unit tests for Joker Engine Core (Slice 1) and Cross-Sim HCI (Slice 2)."""

from __future__ import annotations

import array
import importlib
import io
import math
import subprocess
import sys
import threading
import time
import tkinter as tk
import types
import wave
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    bios,
    bios_mirror,
    chat_backend,
    chat_ui,
    dcs_runtime,
    dcs_tools,
    highlight,
    hud_overlay,
    sapi_worker,
    sim_assistant,
    sim_registry,
    tactical,
    tts,
    world_state,
)
from dcsctl.adapters.chat_backend import NativeMailbox
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.assists import FlightContext, ThreatState
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosOutput
from dcsctl.core.chat import ChatSettings
from dcsctl.core.dcsbios import ACFT_NAME, ExportMemory
from dcsctl.core.errors import DcsctlError, IoError
from dcsctl.core.flight_phase import (
    PhaseAssessment,
    TelemetrySample,
    TrendSummary,
    append_telemetry_sample,
    classify_flight_phase,
    format_world_context,
    parse_phase_from_context,
    phase_control_relevance,
    summarize_telemetry_trends,
    world_context_flow,
)
from dcsctl.core.routing_gate import extract_route_signals
from dcsctl.core.semantic_guard import (
    evaluate_repeat_guard,
    format_guard_error,
    is_question_or_negated_action,
)
from dcsctl.core.tactical import (
    format_awacs_call,
    format_gci_picture,
    is_ground_threat,
    parse_tactical_tsv,
)
from dcsctl.core.tts import (
    apply_radio_filter_pcm,
    sanitize_for_speech,
    synthesize_mic_click_pcm,
)
from dcsctl.core.voice import clean_transcript
from dcsctl.sims import bms


def _make_wav_bytes(sample_rate: int = 22050, samples: list[int] | None = None) -> bytes:
    buf = io.BytesIO()
    data = array.array("h", samples if samples is not None else [0, 4000, -4000, 4000, -4000])
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(data.tobytes())
    return buf.getvalue()


def _bios_write_packet(address: int, data: bytes) -> bytes:
    return address.to_bytes(2, "little") + len(data).to_bytes(2, "little") + data


def _make_bios_catalog(entries: dict[str, int]) -> tuple[BiosCatalog, ExportMemory]:
    memory = ExportMemory()
    controls: list[BiosControl] = []
    addr = 0x1000
    for cid, val in entries.items():
        out = BiosOutput(type="integer", address=addr, mask=0xFFFF, shift_by=0, max_value=65535)
        controls.append(
            BiosControl(
                identifier=cid,
                module="FA-18C_hornet",
                category="Test",
                description=cid,
                outputs=(out,),
                inputs=(),
            )
        )
        memory.apply(_bios_write_packet(addr, val.to_bytes(2, "little")), received_at=1.0)
        addr += 2
    cat = BiosCatalog(
        aircraft="test",
        modules=("test",),
        controls=tuple(controls),
        definition_hashes={},
    )
    return cat, memory


def test_flight_phase_ring_and_trends() -> None:
    assert summarize_telemetry_trends(()) == TrendSummary()
    s1 = TelemetrySample(
        timestamp_s=10.0,
        context=FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=True,
            ias_kt=190.0,
            altitude_agl_ft=250.0,
        ),
        threat=ThreatState(radar_lock=True),
        pitch_deg=12.0,
    )
    s2 = TelemetrySample(
        timestamp_s=14.0,
        context=FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=True,
            ias_kt=150.0,
            altitude_agl_ft=500.0,
        ),
        threat=ThreatState(),
        pitch_deg=32.0,
    )
    ring = append_telemetry_sample((), s1, window_s=12.0, max_samples=4)
    ring = append_telemetry_sample(ring, s2, window_s=12.0, max_samples=4)
    assert len(ring) == 2
    trend_stall = summarize_telemetry_trends(ring)
    assert trend_stall.ias_delta_kt == -40.0
    assert trend_stall.recent_threat_s == 4.0
    assert "lower nose" in trend_stall.envelope_warning

    s_back = s1.model_copy(update={"timestamp_s": 5.0})
    assert len(append_telemetry_sample(ring, s_back)) == 1

    s_sink = TelemetrySample(
        timestamp_s=16.0,
        context=FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=True,
            ias_kt=180.0,
            altitude_agl_ft=400.0,
            vertical_speed_fpm=-2200.0,
        ),
        threat=ThreatState(),
    )
    trend_sink = summarize_telemetry_trends((s_sink,))
    assert "pull up" in trend_sink.envelope_warning

    flow_res = world_context_flow(ring, s2.context, s2.threat, 25.0, "", ("HMD OFF",))
    assert flow_res.assessment.phase == "bvr_combat"
    assert "HMD OFF" in flow_res.world_text


def test_flight_phase_classification_relevance_and_formatting() -> None:
    assert classify_flight_phase(FlightContext(), ThreatState()).phase == "offline"
    assert (
        classify_flight_phase(
            FlightContext(
                aircraft="FA-18C_hornet", session="s1", airborne=False, rpm_pct=0.0, ias_kt=0.0
            ),
            ThreatState(),
        ).phase
        == "cold_parking"
    )
    assert (
        classify_flight_phase(
            FlightContext(
                aircraft="FA-18C_hornet", session="s1", airborne=False, rpm_pct=70.0, ias_kt=15.0
            ),
            ThreatState(),
        ).phase
        == "taxi_ground"
    )
    deck_bad = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=False,
            carrier_deck="CVN-74",
            rpm_pct=70.0,
            flaps_down=False,
        ),
        ThreatState(),
    )
    assert deck_bad.phase == "carrier_deck"
    assert "BEFORE salute" in deck_bad.guidance
    deck_ok = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=False,
            carrier_deck="CVN-74",
            rpm_pct=96.0,
            flaps_down=True,
        ),
        ThreatState(),
    )
    assert deck_ok.phase == "carrier_deck"
    assert "Carrier deck:" in deck_ok.guidance
    assert (
        classify_flight_phase(
            FlightContext(
                aircraft="FA-18C_hornet",
                session="s1",
                airborne=True,
                altitude_agl_ft=600.0,
                vertical_speed_fpm=1500.0,
                flaps_down=True,
            ),
            ThreatState(),
        ).phase
        == "takeoff_climb"
    )
    bvr = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet", session="s1", airborne=True, altitude_agl_ft=18000.0
        ),
        ThreatState(),
        tactical_summary="Bandit1 (Su-24M): BRA 110 for 28.5 NM, 5000 ft.",
    )
    assert bvr.phase == "bvr_combat"
    assert "28.5 NM" in bvr.summary
    assert (
        classify_flight_phase(
            FlightContext(
                aircraft="FA-18C_hornet", session="s1", airborne=True, altitude_agl_ft=8000.0
            ),
            ThreatState(),
            tactical_summary="Clear picture.",
        ).phase
        == "cruise_nav"
    )
    wvr = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet", session="s1", airborne=True, altitude_agl_ft=8000.0
        ),
        ThreatState(missile_launch=True),
    )
    assert wvr.phase == "wvr_dogfight"
    assert "UNDER THREAT" in wvr.summary
    assert (
        classify_flight_phase(
            FlightContext(
                aircraft="FA-18C_hornet",
                session="s1",
                airborne=True,
                gear_down=True,
                altitude_agl_ft=1200.0,
                ias_kt=150.0,
            ),
            ThreatState(),
        ).phase
        == "approach_landing"
    )


def test_phase_control_relevance_and_world_text_formatting() -> None:
    assert phase_control_relevance("offline", "Wheel Brake", "brakes") == 0
    assert phase_control_relevance("cruise_nav", "Wheel Brake Left", "brakes") == -1
    assert phase_control_relevance("cruise_nav", "Wheel Brake Left", "wheel brake test") == 0
    assert phase_control_relevance("wvr_dogfight", "Landing Gear Handle - DOWN", "lock") == -1
    assert phase_control_relevance("wvr_dogfight", "Landing Gear Handle - DOWN", "drop gear") == 0
    assert phase_control_relevance("carrier_deck", "Landing Gear Up", "salute") == -1
    assert phase_control_relevance("carrier_deck", "Landing Gear Up", "gear up") == 0
    assert phase_control_relevance("cold_parking", "AIM-120 AMRAAM Select", "battery on") == -1
    assert phase_control_relevance("cold_parking", "AIM-120 AMRAAM Select", "amraam test") == 0
    assert phase_control_relevance("bvr_combat", "Sensor Control Switch - Right", "lock him") == 1
    assert phase_control_relevance("cruise_nav", "Seat Height Adjust", "move seat") == 0

    bvr = PhaseAssessment(phase="bvr_combat", summary="Flight phase: BVR_COMBAT.", guidance="AACQ.")
    trend_p = TrendSummary(
        window_s=8.0,
        sample_count=5,
        ias_delta_kt=-20.0,
        agl_delta_ft=400.0,
        pitch_deg=32.0,
        envelope_warning="Lower nose!",
    )
    assert format_world_context(PhaseAssessment(phase="offline"), TrendSummary()) == ""
    txt = format_world_context(bvr, trend_p, ("MASTER CAUTION", "  "))
    assert "BVR_COMBAT" in txt
    assert "pitch 32 deg" in txt
    assert "Envelope warning:" in txt
    txt_np = format_world_context(
        bvr, TrendSummary(window_s=6.0, sample_count=3, ias_delta_kt=5.0, agl_delta_ft=100.0)
    )
    assert "Trend (6s):" in txt_np
    assert "pitch" not in txt_np
    assert parse_phase_from_context("Flight phase: BVR_COMBAT, UNDER THREAT.") == (
        "bvr_combat",
        True,
    )
    assert parse_phase_from_context("Flight state: AIRBORNE, 300 kt") == ("cruise_nav", False)
    assert parse_phase_from_context("Flight state: ON GROUND, 0 kt") == ("taxi_ground", False)
    assert parse_phase_from_context("unrelated") == ("offline", False)


def test_semantic_guard_polite_stop_and_plain_english_errors() -> None:
    assert not is_question_or_negated_action("Can you lock him up?")
    assert not is_question_or_negated_action("Could you deploy flaps?")
    assert not is_question_or_negated_action("Would you turn on master arm?")
    assert bool(is_question_or_negated_action("Can you tell me where the bandit is?"))
    assert bool(is_question_or_negated_action("Is my landing gear down?"))
    assert not is_question_or_negated_action("Stop telling me that, lock him up!")
    assert bool(is_question_or_negated_action("Stop, cancel that"))
    assert bool(is_question_or_negated_action("Don't lower the gear"))

    assert "NOT an aircraft fault" in format_guard_error("question_or_negated")
    assert "opposite direction" in format_guard_error("opposite_direction")
    assert "air-to-air radar" in format_guard_error("non_radar_aircraft_lock_blocked")
    assert "repeated call" in format_guard_error("weapon_release_blocked")
    assert format_guard_error("Custom message.") == "Custom message."
    assert format_guard_error("   ") == ""


def test_core_tts_brevity_dsp_and_mic_click() -> None:
    cleaned = sanitize_for_speech(
        "F-18 Radar: sent and released. Aircraft effect unverified; no retry. [Keybind: RAlt+L]"
    )
    assert cleaned == "F-18 Radar: sent."
    raw = array.array("h", [0, 5000, -5000, 3000, -3000] * 20).tobytes()
    assert apply_radio_filter_pcm(raw, 22050, profile="intercom", gain=1.2) != raw
    assert apply_radio_filter_pcm(raw, 22050, profile="clean", gain=1.0) != raw
    assert apply_radio_filter_pcm(raw, 22050, profile="vhf", gain=1.4) != raw
    click_in = synthesize_mic_click_pcm(22050, "in")
    click_out = synthesize_mic_click_pcm(22050, "out")
    assert len(click_in) >= 32
    assert click_in != click_out
    with pytest.raises(ValueError, match="positive"):
        synthesize_mic_click_pcm(0, "in")


def test_bios_mirror_peek_and_cockpit_lamp_extractors() -> None:
    mirror = bios_mirror.BiosMirror()
    mirror._session = "s1"
    mirror._aircraft = "FA-18C_hornet"
    mirror._frames = 12
    mem, frames = mirror.peek("s1", "FA-18C_hornet")
    assert frames == 12
    assert isinstance(mem, ExportMemory)
    _, miss_frames = mirror.peek("s2", "FA-18C_hornet")
    assert miss_frames == 0

    fa18_cat, fa18_mem = _make_bios_catalog(
        {
            "MASTER_CAUTION_LT": 1,
            "RH_ADV_CW": 1,
            "RH_ADV_SAM": 1,
            "LS_LOCK": 1,
            "LS_SHOOT": 1,
            "MASTER_ARM_SW": 1,
            "MASTER_MODE_AA_LT": 1,
            "HMD_OFF_BRT": 0,
            "FLAP_SW": 1,
        }
    )
    alerts, threat = world_state._extract_fa18_cockpit(fa18_cat, fa18_mem, ThreatState())
    assert "MASTER CAUTION" in alerts
    assert "RWR CW LAUNCH" in alerts
    assert "SHOOT CUE" in alerts
    assert "Master Arm ARM" in alerts
    assert "Mode A/A" in alerts
    assert "HMD OFF" in alerts
    assert "Flaps HALF" in alerts
    assert threat.missile_launch is True
    assert threat.emitters == 2

    fa18_ag_cat, fa18_ag_mem = _make_bios_catalog({"MASTER_ARM_SW": 0, "MASTER_MODE_AG_LT": 1})
    ag_alerts, ag_threat = world_state._extract_fa18_cockpit(
        fa18_ag_cat, fa18_ag_mem, ThreatState()
    )
    assert "Master Arm SAFE" in ag_alerts
    assert "Mode A/G" in ag_alerts
    assert ag_threat.missile_launch is False

    str_ctrl = BiosControl(
        identifier="STR_FIELD",
        module="test",
        category="Test",
        description="s",
        outputs=(BiosOutput(type="string", address=0x2000, max_length=4),),
        inputs=(),
    )
    str_cat = BiosCatalog(
        aircraft="test", modules=("test",), controls=(str_ctrl,), definition_hashes={}
    )
    assert world_state._read_int_field(str_cat, ExportMemory(), "MISSING") is None
    assert world_state._read_int_field(str_cat, ExportMemory(), "STR_FIELD") is None

    f16_cat, f16_mem = _make_bios_catalog(
        {
            "LIGHT_MASTER_CAUTION": 1,
            "LIGHT_RWR_MSL_LAUNCH": 1,
            "LIGHT_RWR_ACTIVITY": 1,
            "MASTER_ARM_SW": 2,
            "FCR_PWR_SW": 0,
            "RF_SW": 0,
        }
    )
    f16_alerts, f16_threat = world_state._extract_f16_cockpit(f16_cat, f16_mem, ThreatState())
    assert "MASTER CAUTION" in f16_alerts
    assert "RWR MISSILE LAUNCH" in f16_alerts
    assert "Master Arm ARM" in f16_alerts
    assert "FCR POWER OFF (NO RAD)" in f16_alerts
    assert "RF SILENT (NO RAD)" in f16_alerts
    assert f16_threat.missile_launch is True

    f16_q_cat, f16_q_mem = _make_bios_catalog({"RF_SW": 1})
    f16_q_alerts, f16_q_threat = world_state._extract_f16_cockpit(
        f16_q_cat, f16_q_mem, ThreatState()
    )
    assert "RF QUIET (NO RAD)" in f16_q_alerts
    assert f16_q_threat.missile_launch is False

    assert world_state._parse_optional_deg({}, "k") is None
    assert world_state._parse_optional_deg({"k": "bad"}, "k") is None
    assert world_state._parse_optional_deg({"k": "nan"}, "k") is None
    assert world_state._parse_optional_deg({"k": str(math.pi / 6.0)}, "k") == pytest.approx(30.0)


def test_world_engine_dcs_tactical_and_optional_sims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fa18_cat, fa18_mem = _make_bios_catalog({"LS_SHOOT": 1})
    f16_cat, f16_mem = _make_bios_catalog({"FCR_PWR_SW": 0})
    world_state.reset_world_engine()
    eng = world_state.get_world_engine()
    assert eng.latest() is None
    eng.set_window_s(15.0)
    assert eng.read_dcs_cockpit_state(tmp_path, {}, ThreatState())[0] == ()
    assert (
        eng.read_dcs_cockpit_state(tmp_path, {"aircraft": "F-15C", "session": "s1"}, ThreatState())[
            0
        ]
        == ()
    )
    assert (
        eng.read_dcs_cockpit_state(
            tmp_path, {"aircraft": "FA-18C_hornet", "session": "s1"}, ThreatState()
        )[0]
        == ()
    )
    assert (
        eng.read_dcs_cockpit_state(
            tmp_path, {"aircraft": "FA-18C_hornet", "session": "s1"}, ThreatState()
        )[0]
        == ()
    )

    bios.definitions(tmp_path).mkdir(parents=True)
    eng._catalog_cache.clear()
    monkeypatch.setattr(bios, "load_catalog", MagicMock(side_effect=DcsctlError("corrupt")))
    assert eng._get_bios_catalog(tmp_path, "FA-18C_hornet") is None

    eng._catalog_cache[(str(tmp_path), "FA-18C_hornet")] = fa18_cat
    eng._catalog_cache[(str(tmp_path), "F-16C_50")] = f16_cat
    fake_mirror = MagicMock()
    monkeypatch.setattr(bios_mirror, "get_mirror", lambda: fake_mirror)
    fake_mirror.peek.return_value = (ExportMemory(), 0)
    assert (
        eng.read_dcs_cockpit_state(
            tmp_path, {"aircraft": "FA-18C_hornet", "session": "s1"}, ThreatState()
        )[0]
        == ()
    )

    bad_mem = ExportMemory()
    bad_mem.apply(_bios_write_packet(ACFT_NAME[0], b"A-10C\x00"), received_at=1.0)
    fake_mirror.peek.return_value = (bad_mem, 5)
    assert (
        eng.read_dcs_cockpit_state(
            tmp_path, {"aircraft": "FA-18C_hornet", "session": "s1"}, ThreatState()
        )[0]
        == ()
    )

    fake_mirror.peek.return_value = (fa18_mem, 5)
    fa18_out, _ = eng.read_dcs_cockpit_state(
        tmp_path, {"aircraft": "FA-18C_hornet", "session": "s1"}, ThreatState()
    )
    assert "SHOOT CUE" in fa18_out
    fake_mirror.peek.return_value = (f16_mem, 5)
    f16_out, _ = eng.read_dcs_cockpit_state(
        tmp_path, {"aircraft": "F-16C_50", "session": "s1"}, ThreatState()
    )
    assert "FCR POWER OFF (NO RAD)" in f16_out


def test_world_engine_async_tactical_and_sampling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_state.reset_world_engine()
    eng = world_state.get_world_engine()
    eng.maybe_refresh_tactical_async(tmp_path, {"phase": "menu", "session": "s1"})
    fetched = threading.Event()
    monkeypatch.setattr(tactical, "fetch_tactical_snapshot", lambda _p: fetched.set())
    eng.maybe_refresh_tactical_async(tmp_path, {"phase": "simulation", "session": "s1"})
    assert fetched.wait(2.0)
    eng.maybe_refresh_tactical_async(tmp_path, {"phase": "simulation", "session": "s1"})
    eng._last_tac_refresh_at = 0.0
    eng._tac_refreshing = False
    err_done = threading.Event()

    def _fail_tac(_p: Path) -> None:
        err_done.set()
        raise DcsctlError("offline")

    monkeypatch.setattr(tactical, "fetch_tactical_snapshot", _fail_tac)
    eng.maybe_refresh_tactical_async(tmp_path, {"phase": "simulation", "session": "s1"})
    assert err_done.wait(2.0)
    time.sleep(0.05)

    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda _p, _age: {
            "phase": "simulation",
            "aircraft": "FA-18C_hornet",
            "session": "s1",
            "flight.ias_mps": "150.0",
            "flight.altitude_agl_m": "1000.0",
        },
    )
    monkeypatch.setattr(tactical, "fetch_tactical_snapshot", lambda _p: None)
    snap = eng.sample_active(
        ChatSettings(dcs_dir=str(tmp_path)), allow_tactical_refresh=True, sync_tactical=True
    )
    assert snap is not None
    assert eng.latest() is snap
    txt, assessment = world_state.live_world_context(tmp_path, allow_tactical_refresh=False)
    assert "AIRBORNE" in txt
    assert assessment.phase != "offline"

    monkeypatch.setattr(dcs_runtime, "fresh_bridge_status", lambda _p, _age: None)
    assert world_state.live_world_context(tmp_path)[0] == ""
    assert eng.sample_active(ChatSettings(dcs_dir=str(tmp_path))) is None
    good_plugin = types.SimpleNamespace(rwr_picture=lambda: "Emitter 1 (LOCK): 12 o'clock")
    bad_plugin = types.SimpleNamespace(rwr_picture=MagicMock(side_effect=RuntimeError("boom")))
    opt_ctx = FlightContext(
        sim="bms", aircraft="F-16C_50", session="bms-1", airborne=True, cockpit_notes=("FCR OFF",)
    )
    snap_opt = eng.sample_active(
        ChatSettings(dcs_dir=""),
        optional_live=(good_plugin, opt_ctx, ThreatState(radar_lock=True)),
    )
    assert snap_opt is not None
    assert "Emitter 1" in snap_opt.tactical_summary
    snap_bad = eng.record_optional_sim(bad_plugin, opt_ctx, ThreatState())
    assert snap_bad.tactical_summary == ""
    world_state.reset_world_engine()


def test_bms_notes_rwr_picture_tactical_brief_and_detected_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fd = bms.BmsFlightData(
        kias=380.0,
        currentHeading=90.0,
        lightBits=bms.LIGHTBIT_MASTER_CAUTION | bms.LIGHTBIT_ECM,
        lightBits2=bms.LIGHTBIT2_LAUNCH,
        hsiBits=bms.HSIBIT_FLYING,
        RwrObjectCount=3,
    )
    fd.bearing[0], fd.missileLaunch[0] = math.radians(90.0), 1
    fd.bearing[1], fd.missileActivity[1] = math.radians(180.0), 1
    fd.bearing[2] = float("nan")
    fd2 = bms.BmsFlightData2(
        navMode=3,
        miscBits=bms.MISCBIT_MASTER_ARM_ON | bms.MISCBIT_LASER_ARM | bms.MISCBIT_CAT_III,
        powerBits=bms.POWERBIT_FCR,
        cmdsMode=2,
        pilotsOnline=1,
    )
    notes = bms._extract_ded_notes(fd, fd2)
    assert "MASTER CAUTION" in notes
    assert "ECM XMIT" in notes
    assert "Master Arm ARM" in notes
    assert "Laser ARMED" in notes
    assert "CAT III" in notes
    assert "FCR OFF" not in notes
    fd2_sim = bms.BmsFlightData2(navMode=99, miscBits=bms.MISCBIT_MASTER_ARM_SIM)
    assert "Master Arm SIM" in bms._extract_ded_notes(fd, fd2_sim)

    pic = bms.format_rwr_picture(fd, 90.0)
    assert "LAUNCH" in pic
    assert "12 o'clock" in pic
    assert "LOCK" in pic
    assert "3 o'clock" in pic
    assert "no emitters" in bms.format_rwr_picture(bms.BmsFlightData(RwrObjectCount=0), 0.0)
    fd_nan = bms.BmsFlightData(RwrObjectCount=1)
    fd_nan.bearing[0] = float("nan")
    assert "no valid emitter" in bms.format_rwr_picture(fd_nan, None)
    fd_search = bms.BmsFlightData(RwrObjectCount=1)
    fd_search.bearing[0] = 0.0
    assert "SEARCH" in bms.format_rwr_picture(fd_search, None)

    plugin_empty = bms.BmsSimPlugin(reader=lambda _n, _s: None)
    assert plugin_empty.rwr_picture() == ""
    plugin_live = bms.BmsSimPlugin(
        reader=lambda n, _s: bytes(fd) if n == bms.SHM_FLIGHT_DATA else None
    )
    assert "Emitter 1 (LAUNCH)" in plugin_live.rwr_picture()
    # Stale 2D BMS menu shared memory (not In3D / no HSIBIT_FLYING) returns empty RWR & no vector.
    fd_2d = bms.BmsFlightData(kias=380.0, RwrObjectCount=1)
    iv_2d = bms.BmsIntellivibeData(In3D=False)
    plug_2d = bms.BmsSimPlugin(
        reader=lambda n, _s: (
            bytes(fd_2d)
            if n == bms.SHM_FLIGHT_DATA
            else (bytes(iv_2d) if n == bms.SHM_INTELLIVIBE else None)
        )
    )
    assert plug_2d.rwr_picture() == ""
    assert plug_2d.active_vector("stpt")["found"] is False


def test_bms_tactical_brief_detected_module_and_write_hud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pic = "Emitter 1 (LAUNCH): 12 o'clock (brg 090)"
    fake_plug = types.SimpleNamespace(display_name="Falcon BMS", rwr_picture=lambda: pic)
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _en: (fake_plug, FlightContext(sim="bms", aircraft="F-16C_50"), ThreatState()),
    )
    assert "Falcon BMS" in sim_registry.detected_optional_sim_label(("dcs", "bms"))
    assert "Falcon BMS" in chat_backend.detected_module("", ("dcs", "bms"))
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda _en: None)
    assert sim_registry.detected_optional_sim_label(("dcs", "bms")) == ""
    assert "automatic" in chat_backend.detected_module("", ("dcs", "bms"))

    mb = NativeMailbox(tmp_path)
    mb.write_hud("1-1", 12, "ok", "JOKER", "Ready.")
    assert (mb.folder / "hud-banner.txt").read_text(encoding="utf-8").startswith("1-1\n12\nok")

    monkeypatch.setattr(dcs_runtime, "bridge_status", MagicMock(side_effect=DcsctlError("offline")))
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _s: fake_plug)
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _en: (fake_plug, FlightContext(sim="bms", aircraft="F-16C_50"), ThreatState()),
    )
    bms_pic = dcs_tools.tactical_brief(tmp_path, "picture")
    assert bms_pic["session"] == "bms-3d"
    assert "LAUNCH" in bms_pic["summary"]
    with pytest.raises(DcsctlError):
        dcs_tools.tactical_brief(tmp_path, "divert")
    monkeypatch.setattr(
        sim_registry, "load_plugin", lambda _s: types.SimpleNamespace(rwr_picture=lambda: "")
    )
    with pytest.raises(DcsctlError):
        dcs_tools.tactical_brief(tmp_path, "picture")


def test_sim_assistant_salute_omitted_value_label_fallback_and_phase_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    settings = store.settings().model_copy(update={"commands_enabled": True, "gear_enabled": True})
    store.save_settings(settings)
    disc = {"d1672": ("FA-18C_hornet", "s1", "Pilot Salute", "bind")}
    called: list[tuple[str, Any]] = []

    def fake_exec(_s: Any, cid: str, val: Any, *_a: Any, **_kw: Any) -> str:
        called.append((cid, val))
        return "Pilot Salute: sent."

    monkeypatch.setattr(dcs_tools, "execute", fake_exec)
    out, _ = sim_assistant._exec_command(
        store, settings, {"command_id": "pilot salute"}, disc, threading.Event(), "salute", "c"
    )
    assert out == "Pilot Salute: sent."
    assert called == [("d1672", None)]

    with pytest.raises(ValueError, match="Invalid execute_command keys"):
        sim_assistant._exec_command(
            store, settings, {"command_id": "x", "bad": 1}, {}, threading.Event(), "hi", "c"
        )
    with pytest.raises(ValueError, match="more_steps must be a boolean"):
        sim_assistant._exec_command(
            store,
            settings,
            {"command_id": "x", "more_steps": "yes"},
            {},
            threading.Event(),
            "hi",
            "c",
        )
    with pytest.raises(ValueError, match="Discover the command"):
        sim_assistant._exec_command(
            store, settings, {"command_id": "   "}, {}, threading.Event(), "hi", "c"
        )
    with pytest.raises(ValueError, match="Unknown command_id"):
        sim_assistant._exec_command(
            store, settings, {"command_id": "nope"}, {}, threading.Event(), "hi", "c"
        )
    assert (
        sim_assistant._skip_candidate(
            "engage radar",
            "FA-18C_hornet",
            "Landing Gear Handle - DOWN",
            "bind",
            False,
            phase="wvr_dogfight",
        )
        is True
    )
    assert (
        sim_assistant._skip_candidate(
            "brakes",
            "F-16C_50",
            "Brake Channel Switch",
            "bind",
            False,
            air_brk=True,
            phase="offline",
        )
        is True
    )


def test_sapi_worker_audio_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert sapi_worker.speed_to_sapi_rate(1.0) == 1
    assert sapi_worker.speed_to_sapi_rate(2.0) == 4
    assert sapi_worker.speed_to_sapi_rate(0.1) == -3
    assert sapi_worker.resolve_output_device("   ") is None
    fake_devices = [
        {"name": "Mic In", "max_output_channels": 0},
        {"name": "Headset Earphone", "max_output_channels": 2},
        {"name": "Headset Earphone", "max_output_channels": 2},
        {"name": "   ", "max_output_channels": 2},
    ]
    fake_sd = types.SimpleNamespace(
        query_devices=lambda: fake_devices, play=MagicMock(), stop=MagicMock()
    )
    fake_np = types.SimpleNamespace(frombuffer=lambda b, dtype="<i2": b)
    real_import = importlib.import_module

    def mock_import(name: str, package: str | None = None) -> Any:
        if name == "sounddevice":
            return fake_sd
        if name == "numpy":
            return fake_np
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", mock_import)
    assert sapi_worker.resolve_output_device("headset") == 1
    assert sapi_worker.resolve_output_device("nonexistent") is None
    assert sapi_worker.list_output_devices() == ("Headset Earphone",)

    cancel = threading.Event()
    assert sapi_worker.play_pcm16_interruptible(b"", 22050, cancel) is False
    assert sapi_worker.play_pcm16_interruptible(b"\x01", 22050, cancel) is False
    cancel.set()
    assert sapi_worker.play_pcm16_interruptible(b"\x00\x00" * 10, 22050, cancel) is False
    cancel.clear()
    assert sapi_worker.play_pcm16_interruptible(b"\x00\x00" * 10, 22050, cancel, device=1) is True

    cancel2 = threading.Event()
    threading.Timer(0.01, cancel2.set).start()
    assert sapi_worker.play_pcm16_interruptible(b"\x00\x00" * 22050, 22050, cancel2) is False
    assert fake_sd.stop.called

    fake_sd.play = MagicMock(side_effect=RuntimeError("audio busy"))
    assert sapi_worker.play_pcm16_interruptible(b"\x00\x00" * 10, 22050, threading.Event()) is False

    fake_sd.play = MagicMock()
    sapi_worker.play_mic_click("in", device_name="headset")
    assert fake_sd.play.call_args.kwargs["device"] == 1
    fake_sd.play = MagicMock(side_effect=RuntimeError("no audio"))
    sapi_worker.play_mic_click("out")

    def fail_sd(name: str, package: str | None = None) -> Any:
        if name == "sounddevice":
            raise ImportError("missing")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", fail_sd)
    assert sapi_worker.resolve_output_device("headset") is None
    assert sapi_worker.list_output_devices() == ()
    assert sapi_worker.play_pcm16_interruptible(b"\x00\x00" * 10, 22050, threading.Event()) is False


def test_sapi_worker_persistent_process_and_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    w_lin = sapi_worker.PersistentSapiWorker(female=True, speed=1.0)
    assert w_lin._ensure_started() is None
    assert w_lin.synthesize_wav("hi", tmp_path / "a.wav") is False
    assert w_lin.speak_direct_async("hi", threading.Event()) is False
    w_lin.cancel()
    w_lin.close()

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", MagicMock(side_effect=OSError("no ps")))
    w_err = sapi_worker.PersistentSapiWorker()
    assert w_err._ensure_started() is None

    bad_pipe = MagicMock(stdin=None, stdout=None)
    monkeypatch.setattr(subprocess, "Popen", MagicMock(return_value=bad_pipe))
    assert w_err._ensure_started() is None
    bad_pipe.terminate.assert_called_once()

    bad_ready = MagicMock(stdin=io.StringIO(), stdout=io.StringIO("FAIL\n"))
    monkeypatch.setattr(subprocess, "Popen", MagicMock(return_value=bad_ready))
    assert w_err._ensure_started() is None
    bad_ready.terminate.assert_called_once()

    class FakeSapiProc:
        def __init__(self, responses: list[str], *, fail_write: bool = False) -> None:
            self._responses = iter(responses)
            self._fail_write = fail_write
            self._terminated = False
            self.stdin = self
            self.stdout = self

        def poll(self) -> int | None:
            return 0 if self._terminated else None

        def write(self, data: str) -> int:
            if self._fail_write and not data.startswith(("VOICE", "RATE")):
                raise OSError("broken pipe")
            if data.startswith("WAV|"):
                Path(data.split("|", 2)[1]).write_bytes(_make_wav_bytes())
            return len(data)

        def flush(self) -> None:
            pass

        def readline(self) -> str:
            return next(self._responses, "")

        def terminate(self) -> None:
            self._terminated = True

    proc1 = FakeSapiProc(["READY\n", "OK\n", "STARTED\n", "STARTED\n", "ERR\n"])
    monkeypatch.setattr(subprocess, "Popen", MagicMock(return_value=proc1))
    w = sapi_worker.register_worker(sapi_worker.PersistentSapiWorker(female=True, speed=1.0))
    assert w.synthesize_wav("Fox three", tmp_path / "out.wav") is True
    c_evt = threading.Event()
    c_evt.set()
    assert w.speak_direct_async("Fox three", c_evt) is False
    monkeypatch.setattr(threading.Event, "wait", lambda _self, _t=None: False)
    assert w.speak_direct_async("Short", threading.Event()) is True
    assert w.speak_direct_async("Err", threading.Event()) is False
    sapi_worker._cleanup_workers()
    assert proc1._terminated is True

    # Running proc with stdout=None on cancel() branch (both speaking_direct True/False), plus close
    no_out_proc = MagicMock(stdin=io.StringIO(), stdout=None)
    no_out_proc.poll.return_value = None
    w_no_out = sapi_worker.PersistentSapiWorker()
    w_no_out._proc = no_out_proc
    w_no_out.cancel()  # non-blocking no-op when _speaking_direct is False
    w_no_out._speaking_direct = True
    w_no_out.cancel()
    exited_proc = FakeSapiProc(["READY\n"])
    exited_proc._terminated = True
    w_ex = sapi_worker.PersistentSapiWorker()
    w_ex._proc = exited_proc  # type: ignore[assignment]
    w_ex.close()

    monkeypatch.setattr(
        subprocess, "Popen", MagicMock(return_value=FakeSapiProc(["READY\n"], fail_write=True))
    )
    w_b = sapi_worker.PersistentSapiWorker()
    assert w_b.synthesize_wav("hi", tmp_path / "b.wav") is False
    monkeypatch.setattr(
        subprocess, "Popen", MagicMock(return_value=FakeSapiProc(["READY\n"], fail_write=True))
    )
    assert w_b.speak_direct_async("hi", threading.Event()) is False


def test_speak_with_persistent_sapi_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    w_reg = sapi_worker.register_worker(sapi_worker.PersistentSapiWorker())
    w_unreg = sapi_worker.PersistentSapiWorker()
    fake_bk = types.SimpleNamespace(_worker=w_reg, _fallback=types.SimpleNamespace(_worker=w_unreg))
    sapi_worker.close_backend_worker(fake_bk)
    assert w_reg not in sapi_worker._WORKERS
    w_mock = MagicMock()
    c_cancel = threading.Event()
    c_cancel.set()
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", c_cancel) is False
    w_mock.synthesize_wav.return_value = False
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", threading.Event()) is False

    c_after = threading.Event()

    def synth_then_cancel(_t: str, p: Path) -> bool:
        p.write_bytes(_make_wav_bytes())
        c_after.set()
        return True

    w_mock.synthesize_wav.side_effect = synth_then_cancel
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", c_after) is False

    def synth_bad_wav(_t: str, p: Path) -> bool:
        p.write_bytes(b"not-a-wav")
        return True

    w_mock.synthesize_wav.side_effect = synth_bad_wav
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", threading.Event()) is False

    def synth_good_wav(_t: str, p: Path) -> bool:
        p.write_bytes(_make_wav_bytes())
        return True

    w_mock.synthesize_wav.side_effect = synth_good_wav
    monkeypatch.setattr(sapi_worker, "play_pcm16_interruptible", lambda *_a, **_kw: True)
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", threading.Event()) is True
    assert (
        sapi_worker.speak_with_persistent_sapi(w_mock, "hi", threading.Event(), radio_effect=False)
        is True
    )
    c_play = threading.Event()

    def play_cancel(*_a: Any, **_kw: Any) -> bool:
        c_play.set()
        return False

    monkeypatch.setattr(sapi_worker, "play_pcm16_interruptible", play_cancel)
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", c_play) is False
    monkeypatch.setattr(sapi_worker, "play_pcm16_interruptible", lambda *_a, **_kw: False)
    w_mock.speak_direct_async.return_value = True
    assert sapi_worker.speak_with_persistent_sapi(w_mock, "hi", threading.Event()) is True


def test_tts_adapter_female_sapi_and_speech_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    wb = tts.WindowsSapiBackend(female=True, radio_effect=False)
    wb.interrupt()
    fake_worker = MagicMock()
    monkeypatch.setattr(tts, "PersistentSapiWorker", lambda **_kw: fake_worker)
    monkeypatch.setattr(tts, "register_worker", lambda w: w)
    monkeypatch.setattr(tts, "speak_with_persistent_sapi", lambda *_a, **_kw: True)
    wb.speak("Copy")
    wb.speak("Roger")
    wb.interrupt()
    fake_worker.cancel.assert_called_once()

    ps_calls: list[str] = []

    def fake_ps(sc: str, _env: dict[str, str]) -> bool:
        ps_calls.append(sc)
        return True

    monkeypatch.setattr(tts, "speak_with_persistent_sapi", lambda *_a, **_kw: False)
    monkeypatch.setattr(tts, "_run_powershell", fake_ps)
    wb.speak("Fallback text")
    assert len(ps_calls) == 1

    warmed: list[bool] = []
    interrupted: list[bool] = []

    class WarmBackend:
        def speak(self, text: str) -> None:
            pass

        def warm(self) -> None:
            warmed.append(True)

        def interrupt(self) -> None:
            interrupted.append(True)

    sq = tts.SpeechQueue(backend=WarmBackend())
    sq.warm()
    assert warmed == [True]
    sq.enqueue("One")
    sq.interrupt(clear_queue=False)
    assert interrupted == [True]
    assert sq.speak_next() == "One"
    sq.enqueue("Two")
    sq.set_muted(True)
    assert len(interrupted) == 2
    assert sq.speak_next() == ""

    class PlainBackend:
        def speak(self, text: str) -> None:
            pass

    sq_plain = tts.SpeechQueue(backend=PlainBackend())
    sq_plain.warm()
    sq_plain.interrupt()


def test_tts_adapter_kokoro_cache_and_interrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "kokoro-v1.0.int8.onnx").write_bytes(b"m")
    (tmp_path / "voices-v1.0.bin").write_bytes(b"v")
    fb_spoken: list[str] = []
    fb_int: list[bool] = []

    class IntFallback:
        def speak(self, text: str) -> None:
            fb_spoken.append(text)

        def interrupt(self) -> None:
            fb_int.append(True)

    class PlainFallback:
        def speak(self, text: str) -> None:
            pass

    real_import = importlib.import_module

    def no_kokoro(name: str, package: str | None = None) -> Any:
        if name == "kokoro_onnx":
            raise ImportError("no kokoro")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", no_kokoro)
    assert tts.KokoroBackend(model_dir=tmp_path / "empty").warm() is False
    kb = tts.KokoroBackend(model_dir=tmp_path, fallback=IntFallback())
    assert kb.warm() is False
    kb.interrupt()
    assert fb_int == [True]

    class FakeArr:
        def __mul__(self, _o: float) -> FakeArr:
            return self

        def astype(self, _d: str) -> FakeArr:
            return self

        def tobytes(self) -> bytes:
            return b"\x00\x00" * 16

    class FakeEngine:
        def __init__(self, _m: str, _v: str) -> None:
            pass

        def create(self, text: str, **_kw: Any) -> tuple[FakeArr, int]:
            if text == "cancel_mid":
                kb._cancel.set()
            if text == "boom_cancelled":
                kb._cancel.set()
                raise RuntimeError("boom")
            return FakeArr(), 24000

    def mock_kokoro(name: str, package: str | None = None) -> Any:
        if name == "kokoro_onnx":
            return types.SimpleNamespace(Kokoro=FakeEngine)
        if name == "numpy":
            return types.SimpleNamespace(clip=lambda s, _a, _b: s)
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", mock_kokoro)
    assert kb.warm() is True
    assert kb.warm() is True
    monkeypatch.setattr(tts, "play_pcm16_interruptible", lambda *_a, **_kw: True)
    for i in range(tts.KOKORO_CACHE_MAX + 1):
        kb.speak(f"phrase {i}")
    assert len(kb._cache) == tts.KOKORO_CACHE_MAX
    kb.speak("x" * (tts.KOKORO_CACHE_MAX_CHARS + 5))
    kb.speak("cancel_mid")
    kb.speak("boom_cancelled")
    assert fb_spoken == []
    monkeypatch.setattr(tts, "play_pcm16_interruptible", lambda *_a, **_kw: False)
    kb.speak("Fallback audio")
    assert fb_spoken == ["Fallback audio"]

    kb_plain = tts.KokoroBackend(model_dir=tmp_path, fallback=PlainFallback())
    kb_plain.interrupt()


def test_hud_overlay_lifecycle_and_wire_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_win = MagicMock()
    fake_win.winfo_screenwidth.return_value = 1920
    fake_win.winfo_reqwidth.return_value = 300
    fake_frame = MagicMock()
    fake_frame.winfo_ismapped.return_value = False
    monkeypatch.setattr(tk, "Toplevel", lambda _m: fake_win)
    monkeypatch.setattr(tk, "StringVar", lambda **_kw: MagicMock())
    monkeypatch.setattr(ttk, "Frame", lambda *_a, **_kw: fake_frame)
    monkeypatch.setattr(ttk, "Label", lambda *_a, **_kw: MagicMock())
    monkeypatch.setattr(hud_overlay, "_make_clickthrough_win32", lambda _w: None)

    ov = hud_overlay.HudOverlay(MagicMock(), enabled=False)
    ov._reposition()
    ov.clear_banner()
    ov.set_status("ok", "● JOKER READY")
    ov.show_banner("ok", "JOKER", "Hello", ttl_s=10)
    ov.set_enabled(True)
    ov.set_status("listening", "● JOKER LISTENING")
    ov.show_banner("ok", "JOKER", "Adaptive banner body", ttl_s=5)
    fake_frame.pack.assert_called()
    fake_frame.winfo_ismapped.return_value = True
    ov.show_banner("warn", "JOKER", "Second body", ttl_s=5)
    ov.tick(now=time.monotonic() - 10.0)  # not yet expired
    ov.tick(now=time.monotonic() + 100.0)  # expired -> clear_banner
    fake_frame.pack_forget.assert_called()
    fake_frame.winfo_ismapped.return_value = False
    ov.show_banner("ok", "JOKER", "", ttl_s=5)
    ov.tick(now=0.0)
    ov.set_enabled(False)
    fake_win.destroy.assert_called()
    ov.destroy()

    wire = hud_overlay.build_hud_banner_wire("1-1", 500, "ok", "JOKER", "Clamped")
    assert wire.splitlines()[1] == "120"
    assert hud_overlay.nuclear_option_hud_dir().name == "nuclear_option"
    hud_overlay.write_hud_files((tmp_path / "hud",), banner_wire=wire, status_wire="ok\nREADY")
    assert (tmp_path / "hud" / "hud-banner.txt").is_file()
    assert (tmp_path / "hud" / "hud-status.txt").is_file()
    bad_path = tmp_path / "file_as_dir"
    bad_path.write_text("x", encoding="utf-8")
    assert hud_overlay.write_hud_files((bad_path,), banner_wire=wire) is False
    hud_overlay.clear_hud_files((tmp_path / "hud", tmp_path / "missing_hud"), "1-9")
    assert not (tmp_path / "hud" / "hud-status.txt").exists()


def _mock_chat_ui_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(chat_ui, "prepare_taskbar", MagicMock())
    monkeypatch.setattr(chat_ui, "set_window_icon", MagicMock())
    for name in ("Tk", "Toplevel", "Listbox", "Canvas"):
        monkeypatch.setattr(tk, name, MagicMock())
    monkeypatch.setattr(tk, "StringVar", lambda **_kw: MagicMock())
    monkeypatch.setattr(tk, "BooleanVar", lambda **_kw: MagicMock(get=lambda: False))
    for name in (
        "Frame",
        "LabelFrame",
        "Button",
        "Label",
        "Entry",
        "Combobox",
        "Checkbutton",
        "Scrollbar",
        "Style",
    ):
        monkeypatch.setattr(ttk, name, MagicMock())
    monkeypatch.setattr(scrolledtext, "ScrolledText", MagicMock())
    monkeypatch.setattr(messagebox, "askyesno", lambda *_a, **_k: True)
    monkeypatch.setattr(messagebox, "showerror", MagicMock())
    monkeypatch.setattr(messagebox, "showinfo", MagicMock())
    monkeypatch.setattr(chat_ui, "ThreadPoolExecutor", MagicMock())


def test_chat_ui_barge_in_world_poll_and_nuclear_option_fanout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_chat_ui_env(monkeypatch)
    monkeypatch.setattr(hud_overlay, "nuclear_option_hud_dir", lambda: tmp_path / "nuc_hud")

    store = ChatStore(tmp_path / "chat_test")
    store.save_settings(
        ChatSettings(
            voice_tts_enabled=False,
            voice_tts_mic_click=False,
            enabled_sims=("dcs", "nuclear_option"),
        )
    )
    win = chat_ui.ChatWindow(store, None)
    win._publish_hud("ok", "JOKER", "Nuclear Option online")
    assert (tmp_path / "nuc_hud" / "hud-banner.txt").is_file()

    eng = world_state.get_world_engine()
    eng._latest = world_state.WorldSnapshot(
        aircraft="Compass", assessment=PhaseAssessment(phase="offline")
    )
    assert win._active_sim_tag() == " · Compass"
    eng._latest = world_state.WorldSnapshot(
        aircraft="FA-18C_hornet", assessment=PhaseAssessment(phase="bvr_combat")
    )
    assert "BVR_COMBAT" in win._active_sim_tag()
    world_state.reset_world_engine()

    win._deliver_transcript("stop")
    win.status.set.assert_called_with("Speech stopped.")  # type: ignore[attr-defined]
    win.voice = MagicMock(state="idle")
    win._voice_start()
    win._wake_result("joker", "")

    wfut: Future[tuple[world_state.WorldSnapshot | None, str]] = Future()
    win.world_job = wfut
    win._poll_world(store.settings())
    wfut.set_result((None, "Aircraft: FA-18C_hornet"))
    win._next_world_sample_at = 0.0
    submitted: list[Any] = []

    def submit_world(fn: Any, arg: Any) -> Future[Any]:
        submitted.append(fn(arg))
        return Future()

    win.assist_pool = MagicMock(submit=submit_world)
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda _e: None)
    win._poll_world(store.settings())
    assert len(submitted) == 1
    win._poll_world(store.settings())

    # Rapid queued voice command drains automatically after in-flight job finishes
    reply_fut: Future[str] = Future()
    reply_fut.set_result("Master arm on.")
    win.jobs = [(reply_fut, win.active, None)]
    win._deliver_transcript("lock him up")
    assert list(win._queued_voice) == ["lock him up"]
    win.tts_job = Future()
    win._poll()
    assert not win._queued_voice
    assert (tmp_path / "nuc_hud" / "hud-banner.txt").is_file()
    empty_tts: Future[str] = Future()
    empty_tts.set_result("")
    win._tts_was_speaking = True
    win.tts_job = empty_tts
    win._poll_wake()
    # Retry status publish when write_hud_files fails
    win._last_status_wire = ""
    monkeypatch.setattr(hud_overlay, "write_hud_files", lambda *_a, **_kw: False)
    win._publish_status("warn", "RETRY")
    assert win._last_status_wire == ""
    win._close()


def test_chat_ui_settings_new_voice_hud_and_ring_controls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_chat_ui_env(monkeypatch)
    store = ChatStore(tmp_path / "chat_settings")
    store.save_settings(ChatSettings(voice_tts_enabled=True))
    win = chat_ui.ChatWindow(store, None)
    values = iter(
        [
            "openrouter",
            "catalogue",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            "ptt",
            "sapi_female",
            "F8",
            "base.en",
            "vhf",
            "1.1",
            "1.5",
            "",
            "30",
            "15",
        ]
    )
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kw: MagicMock(get=MagicMock(return_value=next(values)))
    )
    entries = [MagicMock() for _ in range(3)]
    for entry, text in zip(entries, ["openai/gpt-4.1-mini", "", ""], strict=True):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
    btn = MagicMock()
    monkeypatch.setattr(ttk, "Button", btn)
    win._settings()
    btn.call_args.kwargs["command"]()
    assert win.store.settings().voice_tts_profile == "vhf"
    assert win.store.settings().hud_banner_ttl_s == 30
    assert win.store.settings().world_ring_window_s == 15.0
    win._publish_hud("ok", "JOKER", "No folders")
    win._close()


def test_adversarial_regression_fixes(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1) Takeoff climb with gear still down classifies as takeoff_climb, not approach_landing
    runway_to = classify_flight_phase(
        FlightContext(
            aircraft="FA-18C_hornet",
            session="s1",
            airborne=True,
            altitude_agl_ft=200.0,
            ias_kt=175.0,
            vertical_speed_fpm=1800.0,
            gear_down=True,
            flaps_down=True,
        ),
        ThreatState(),
    )
    assert runway_to.phase == "takeoff_climb"
    nuc_to = classify_flight_phase(
        FlightContext(
            sim="nuclear_option",
            aircraft="FS-20 Vortex",
            session="no-1",
            airborne=True,
            altitude_agl_ft=120.0,
            ias_kt=180.0,
            gear_down=True,
        ),
        ThreatState(),
    )
    assert nuc_to.phase == "takeoff_climb"

    # 2) extract_route_signals never triggers no_aa_radar from SYSTEM prose
    full_sys = (
        sim_assistant.SYSTEM
        + "\nLive aircraft: FA-18C_hornet (session s1).\nFlight state: AIRBORNE\n- d1: Lock [S]"
    )
    assert extract_route_signals(full_sys).no_aa_radar is False

    # 3) Comma-separated repeat fire/shoot calls pass repeat guard
    assert evaluate_repeat_guard("fire, fire", "Fire") == ("satisfied", "")
    assert evaluate_repeat_guard("shoot, shoot", "Fire") == ("satisfied", "")

    # 4) Vocative polite requests, frustrated stop phrases, cancel radar lock, stop jamming
    for ok_phrase in (
        "Joker, can you turn on master arm?",
        "hey joker, could you lower the gear?",
        "please can you drop flares?",
        "can you check if master arm is on and turn it on?",
        "stop rambling and lock him up",
        "stop telling me it failed lock the bandit",
        "stop talking. lock him up!",
        "stop lecturing me! drop flares!",
        "stop arguing, lock him up",
        "Joker, stop talking, flares!",
        "cancel radar lock",
        "stop jamming",
    ):
        assert is_question_or_negated_action(ok_phrase) == ""

    # 5) Phase relevance abbreviations & approach_landing rollout controls
    assert phase_control_relevance("takeoff_climb", "Radar Mode - TWS", "switch to TWS") == 0
    assert phase_control_relevance("takeoff_climb", "DOGFIGHT Switch", "go dgft") == 0
    assert phase_control_relevance("approach_landing", "Anti-Skid Switch - ON", "antiskid on") == 1
    assert phase_control_relevance("approach_landing", "Wheel Brake Both", "brakes on") == 1

    # 6) _context_observed_live grounds flaps/hook/fcr when Cockpit state/alerts is present
    assert sim_assistant._context_observed_live(
        "Cockpit state/alerts: Flaps AUTO; FCR POWER OFF.", "are my flaps auto and is FCR on?"
    )

    # 7) Scrollable settings helper executes all 3 bound callbacks cleanly
    form_cb: list[Any] = []
    canvas_cb: list[Any] = []
    win_cb: list[Any] = []
    fake_canvas = MagicMock(
        bind=lambda _ev, fn: canvas_cb.append(fn),
        create_window=lambda *_a, **_kw: 7,
    )
    fake_form = MagicMock(bind=lambda _ev, fn: form_cb.append(fn))
    fake_win = MagicMock(bind=lambda _ev, fn: win_cb.append(fn))
    monkeypatch.setattr(tk, "Canvas", lambda *_a, **_kw: fake_canvas)
    monkeypatch.setattr(ttk, "Scrollbar", lambda *_a, **_kw: MagicMock())
    monkeypatch.setattr(ttk, "Frame", lambda *_a, **_kw: fake_form)
    chat_ui._make_scrollable_settings(fake_win, "#0F1113")
    form_cb[0](types.SimpleNamespace())
    canvas_cb[0](types.SimpleNamespace(width=520))
    win_cb[0](types.SimpleNamespace(delta=120))
    fake_canvas.yview_scroll.assert_called_once_with(-1, "units")


def test_sapi_cancel_no_proc_and_ui_drain_while_speaking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w_idle = sapi_worker.PersistentSapiWorker()
    w_idle._speaking_direct = True
    w_idle._proc = None
    w_idle.cancel()

    _mock_chat_ui_env(monkeypatch)
    store = ChatStore(tmp_path / "chat_speaking")
    win = chat_ui.ChatWindow(store, None)
    win.jobs.clear()
    win.tts_job = Future()
    win._last_status_wire = "sentinel"
    win._drain_queued_voice_and_status(store.settings())
    assert win._last_status_wire == "sentinel"
    win._close()


def test_live_hornet_flight_fixes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dcsctl.adapters import chat_backend, dcs_tools, sim_assistant  # noqa: PLC0415
    from dcsctl.core.clickable import ClickableSwitch, find_clickable_switch  # noqa: PLC0415
    from dcsctl.core.voice import clean_transcript  # noqa: PLC0415

    # 1) STT homophones: bandage -> bandits, lockup -> lock up
    assert clean_transcript("lockup the bandage please.") == "lock up the bandits please."

    # 2) Hornet Fox 1/2/3 ranks Gun Trigger above A-G Weapon Release; lock ranks AACQ SCS-Right
    hornet_wpn = [
        types.SimpleNamespace(label="Weapon Release Button", category="Stick", interface="bind"),
        types.SimpleNamespace(
            label="Gun Trigger - SECOND DETENT (Press to shoot)", category="Stick", interface="bind"
        ),
    ]
    assert dcs_tools.rank_commands(hornet_wpn, "fox 1, fox 1")[0].label.startswith("Gun Trigger")
    assert dcs_tools.rank_commands(hornet_wpn, "fox 2, fox 2")[0].label.startswith("Gun Trigger")
    hornet_lock = [
        types.SimpleNamespace(
            label="Throttle Designator Controller - Depress", category="HOTAS", interface="bind"
        ),
        types.SimpleNamespace(
            label="Sensor Control Switch - Right", category="HOTAS", interface="bind"
        ),
    ]
    assert (
        dcs_tools.rank_commands(hornet_lock, "lock up the bandits")[0].label
        == "Sensor Control Switch - Right"
    )

    # 3) Follow-up delegation and Master Arm chaining during repeated Fox calls
    assert is_question_or_negated_action("can you?") == ""
    assert (
        is_question_or_negated_action("can you just do that? I can't repeat that exact command.")
        == ""
    )
    assert evaluate_repeat_guard("fox 1, fox 1", "Master Arm Switch - ARM") == ("satisfied", "")
    assert evaluate_repeat_guard("fox 1, fox 1", "Master Arm Switch - SAFE") == (
        "mismatch",
        "weapon_release_blocked",
    )

    # 4) Clickable switch ranking fixes A/A, Flaps, Master Arm and rejects HOTAS/Right DDI
    sws = (
        ClickableSwitch(element_name="pnt_458", hint="Master Mode Button, A/A"),
        ClickableSwitch(element_name="pnt_107", hint="UFC ADF Function Select Switch"),
        ClickableSwitch(element_name="pnt_234", hint="FLAP Switch, AUTO/HALF/FULL"),
        ClickableSwitch(element_name="pnt_144", hint="HUD Video Control Switch"),
        ClickableSwitch(element_name="pnt_159", hint="Station Jettison Select Button, RIGHT IN"),
        ClickableSwitch(element_name="pnt_49", hint="Master Arm Switch, ARM/SAFE"),
    )
    assert find_clickable_switch(sws, "A/A")[0].element_name == "pnt_458"
    assert find_clickable_switch(sws, "flaps")[0].element_name == "pnt_234"
    assert find_clickable_switch(sws, "Master Arm")[0].element_name == "pnt_49"
    assert find_clickable_switch(sws, "Sensor Control Switch") == ()
    assert find_clickable_switch(sws, "Right DDI") == ()
    assert find_clickable_switch(sws, "button") != ()

    # 5) chat_backend.respond strips duplicated [Debug] lines echoed by LLM
    store = ChatStore(tmp_path / "chat_dedup")
    store.save_settings(ChatSettings(debug_execution=True))
    cid = store.new_chat()
    monkeypatch.setattr(
        sim_assistant, "reply", lambda *_a, **_kw: "Bandits 085 45 nm.\n[Debug] echoed"
    )
    out = chat_backend.respond(store, cid, "where are the bandits?", threading.Event())
    assert out.count("[Debug]") == 1


def test_live_combat_concurrency_and_warnings(tmp_path: Path) -> None:
    from dcsctl.adapters import dcs_runtime, dcs_tools  # noqa: PLC0415
    from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosOutput  # noqa: PLC0415
    from dcsctl.core.dcsbios import ExportMemory  # noqa: PLC0415
    from dcsctl.core.voice import clean_transcript  # noqa: PLC0415

    # 1) New live-combat fixes: wear the bandit, try again can you, SCS Depress demotion + HACQ
    assert clean_transcript("wear the bandit.") == "where are the bandits."
    assert is_question_or_negated_action("try again, can you lock him up?") == ""
    hornet_scs = [
        types.SimpleNamespace(
            label="Sensor Control Switch - Depress", category="HOTAS", interface="bind"
        ),
        types.SimpleNamespace(
            label="Sensor Control Switch - Right", category="HOTAS", interface="bind"
        ),
        types.SimpleNamespace(
            label="Sensor Control Switch - Fwd", category="HOTAS", interface="bind"
        ),
    ]
    assert (
        dcs_tools.rank_commands(hornet_scs, "lock next bandit")[0].label
        == "Sensor Control Switch - Right"
    )
    assert (
        dcs_tools.rank_commands(hornet_scs, "I see them visually, lock them up")[0].label
        == "Sensor Control Switch - Fwd"
    )

    # 2) _action_lock wait_s waits briefly for a background holder to release instead of failing
    (tmp_path / "dcsctl").mkdir(exist_ok=True)
    held = threading.Event()
    release_it = threading.Event()

    def _bg_holder() -> None:
        with dcs_runtime._action_lock(tmp_path):
            held.set()
            release_it.wait(1.0)

    th = threading.Thread(target=_bg_holder, daemon=True)
    th.start()
    assert held.wait(1.0)
    threading.Timer(0.06, release_it.set).start()
    with dcs_runtime._action_lock(tmp_path, wait_s=0.5):
        pass
    th.join(timeout=1.0)

    # 3) FA-18C Dispenser & RWR OFF extraction
    mem = ExportMemory()
    mem.apply(b"\x00\x01\x04\x00\x00\x00\x00\x00")
    cat = BiosCatalog(
        aircraft="FA-18C_hornet",
        modules=("FA-18C_hornet",),
        definition_hashes={},
        controls=(
            BiosControl(
                identifier="CMSD_DISPENSE_SW",
                module="FA-18C_hornet",
                category="Dispenser",
                description="DISPENSER Switch",
                inputs=(),
                outputs=(BiosOutput(type="integer", address=0x0100, mask=0x0003, shift_by=0),),
            ),
            BiosControl(
                identifier="RWR_LOWER_LT",
                module="FA-18C_hornet",
                category="RWR",
                description="ALR-67 POWER Light ON",
                inputs=(),
                outputs=(BiosOutput(type="integer", address=0x0102, mask=0x0001, shift_by=0),),
            ),
        ),
    )
    alerts, _ = world_state._extract_fa18_cockpit(cat, mem, ThreatState())
    assert "Dispenser OFF" in alerts
    assert "RWR OFF" in alerts


def test_batch4_mission_brief_and_sam_split(tmp_path: Path) -> None:
    # 1) Mission brief parsing + Air Bandits vs SAM/Ground split
    tsv = (
        "1\ts1\t100.0\n"
        "PLAYER\t2\n"
        "BRIEF\tDefend CVN-74 from inbound MiGs.\n"
        "CONTACT\tsam1\tKub 1S91 str\t1\t9000.0\t10.0\t0.0\t0.0\t0.0\t0.0\n"
        "CONTACT\tmig1\tMiG-29A\t1\t20000.0\t5000.0\t0.0\t-200.0\t0.0\t0.0\n"
    )
    snap = parse_tactical_tsv(tsv)
    assert snap.mission_brief == "Defend CVN-74 from inbound MiGs."
    assert is_ground_threat(snap.contacts[0]) is True
    assert is_ground_threat(snap.contacts[1]) is False

    pic_both = format_gci_picture(snap.contacts, 2, 0.0, 0.0, 0.0)
    assert "Alpha (MiG-29A)" in pic_both
    assert "SAM/Ground (AVOID): Kub 1S91 str" in pic_both
    pic_sam_only = format_gci_picture((snap.contacts[0],), 2, 0.0, 0.0, 0.0)
    assert "Air picture clean." in pic_sam_only
    assert "SAM/Ground (AVOID): Kub 1S91 str" in pic_sam_only

    awacs_dope = format_awacs_call("bogey_dope", snap.contacts, (), 2, 0.0, 0.0, 0.0)
    assert "MiG-29A" in awacs_dope
    assert "SAM/ground" not in awacs_dope
    awacs_pic = format_awacs_call("picture", snap.contacts, (), 2, 0.0, 0.0, 0.0)
    assert "Alpha (MiG-29A)" in awacs_pic
    assert "SAM/Ground (AVOID): Kub 1S91 str" in awacs_pic
    awacs_sam = format_awacs_call("bogey_dope", (snap.contacts[0],), (), 2, 0.0, 0.0, 0.0)
    assert "(SAM/ground)" in awacs_sam

    # 2) World state prepends Mission brief from tactical.tsv
    prof = tmp_path / "dcs_prof"
    (prof / "dcsctl").mkdir(parents=True)
    (prof / "dcsctl" / "tactical.tsv").write_text(tsv, encoding="utf-8")
    tac_txt = world_state._parse_dcs_tactical_file(
        prof,
        {
            "session": "s1",
            "model_time": "101.0",
            "flight.self.Position.x": "0.0",
            "flight.self.Position.z": "0.0",
            "flight.self.Heading": "0.0",
        },
    )
    assert tac_txt.startswith("Mission brief: Defend CVN-74 from inbound MiGs. | ")

    # 3) Whisper homophones
    assert clean_transcript("vector meter the mix") == "vector me to the MiGs"
    assert clean_transcript("vector meet the mix") == "vector me to the MiGs"
    assert clean_transcript("vera, the bandits") == "where are the bandits"


def test_batch4_auto_box_control(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prof = tmp_path / "dcs_prof"
    (prof / "dcsctl").mkdir(parents=True)
    highlight._CLICKABLE_CACHE.clear()
    assert highlight.auto_box_control(prof, "F-15C", "Master Arm") == ""
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Sensor Control Switch - Right") == ""
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Master Arm Switch - ARM") == ""
    (prof / "dcsctl" / "status.txt").write_text(
        "protocol=1\nphase=menu\nsession=s1\nmultiplayer=false\nreal_time=10.0\n",
        encoding="utf-8",
    )
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Master Arm Switch - ARM") == ""
    (prof / "dcsctl" / "status.txt").write_text(
        "protocol=1\nphase=simulation\nsession=s1\nmultiplayer=false\nreal_time=10.0\n",
        encoding="utf-8",
    )
    inst = tmp_path / "dcs_inst"
    clk = inst / "Mods" / "aircraft" / "FA-18C" / "Cockpit" / "Scripts" / "clickabledata.lua"
    clk.parent.mkdir(parents=True)
    clk.write_text(
        'elements["pnt_49"] = default_2_position_tumb('
        '_("Master Arm Switch, ARM/SAFE"), 23, 3003, 49)\n',
        encoding="utf-8",
    )

    def _no_install() -> dcs_runtime.DcsInstall:
        raise DcsctlError("no install")

    monkeypatch.setattr(dcs_runtime, "find_install", _no_install)
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Master Arm Switch - ARM") == ""

    monkeypatch.setattr(
        dcs_runtime,
        "find_install",
        lambda: dcs_runtime.DcsInstall(
            path=str(inst), executable="DCS.exe", version=None, modules=()
        ),
    )
    boxed: list[tuple[int, str]] = []

    def _fake_highlight(_p: Path, hid: int, elem: str) -> int:
        boxed.append((hid, elem))
        return 1

    monkeypatch.setattr(highlight, "send_highlight", _fake_highlight)
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Master Arm Switch - ARM") == "pnt_49"
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Master Arm Switch - ARM") == "pnt_49"
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Completely Unknown Lever") == ""
    assert boxed == [(1, "pnt_49"), (1, "pnt_49")]

    def _boom(*_a: object, **_kw: object) -> int:
        raise IoError("timeout")

    monkeypatch.setattr(highlight, "send_highlight", _boom)
    assert highlight.auto_box_control(prof, "FA-18C_hornet", "Master Arm Switch - ARM") == ""
    highlight._CLICKABLE_CACHE.clear()


def test_batch4_fresh_chat_per_boot_and_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_chat_ui_env(monkeypatch)
    store = ChatStore(tmp_path / "fresh_chat_store")
    store.save_settings(
        ChatSettings(router="relay", voice_tts_enabled=False, voice_tts_mic_click=False)
    )
    old_chat = store.new_chat("Old sortie")
    store.append(old_chat, "user", "old command")
    win = chat_ui.ChatWindow(store, None)
    assert win.store.settings().router == "relay"
    assert win.active != old_chat
    assert store.messages(win.active) == []

    # First session snapshot sets _last_sim_session without rotating
    s1_fut: Future[tuple[world_state.WorldSnapshot | None, str]] = Future()
    s1_fut.set_result((world_state.WorldSnapshot(aircraft="FA-18C_hornet", session="s1"), "FA-18C"))
    win.world_job = s1_fut
    win._poll_world(store.settings())
    assert win._last_sim_session == "s1"
    first_active = win.active

    # Non-empty chat + new session s2 rotates to a fresh chat
    store.append(win.active, "user", "check radar")
    s2_fut: Future[tuple[world_state.WorldSnapshot | None, str]] = Future()
    s2_fut.set_result((world_state.WorldSnapshot(aircraft="FA-18C_hornet", session="s2"), "FA-18C"))
    win.world_job = s2_fut
    win._poll_world(store.settings())
    assert win._last_sim_session == "s2"
    assert win.active != first_active
    assert win.native_chat == win.active
    win._close()
