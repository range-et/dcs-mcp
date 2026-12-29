# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for Auto-CMS, sim registry, Kokoro TTS, flight context, MCP & profiles."""

from __future__ import annotations

import email.message
import importlib
import json
import threading
import time
import tkinter as tk
import types
import urllib.error
import urllib.request
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    auto_cms,
    chat_backend,
    chat_cli,
    chat_store,
    chat_ui,
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    highlight,
    launcher,
    mcp_server,
    sim_registry,
    slash_commands,
    tactical,
    trace_store,
    tts,
)
from dcsctl.adapters import sim_assistant as agent
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.voice import ContinuousCapture, VoiceController, WakeListener
from dcsctl.core.assists import (
    AssistDecision,
    CombatBrainProfile,
    FlightContext,
    ThreatState,
    advise_evasion,
    decide_auto_cms,
    format_flight_context,
    parse_dcs_flight_context,
)
from dcsctl.core.chat import ChatSettings
from dcsctl.core.clickable import ClickableSwitch
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.voice import GATE_HANG_FRAMES, GATE_MIN_SPEECH_FRAMES


def test_assists_core_decisions() -> None:
    ground = FlightContext(airborne=False, altitude_agl_ft=0.0)
    assert decide_auto_cms(ground, ThreatState(missile_launch=True), 0.0, 10.0).reason == "inactive"
    paused = FlightContext(airborne=True, paused=True, altitude_agl_ft=5000.0)
    assert decide_auto_cms(paused, ThreatState(missile_launch=True), 0.0, 10.0).reason == "inactive"
    mp = FlightContext(airborne=True, multiplayer=True, altitude_agl_ft=5000.0)
    assert decide_auto_cms(mp, ThreatState(missile_launch=True), 0.0, 10.0).reason == "inactive"
    low = FlightContext(airborne=True, altitude_agl_ft=20.0)
    assert decide_auto_cms(low, ThreatState(missile_launch=True), 0.0, 10.0).reason == "inactive"
    air = FlightContext(airborne=True, altitude_agl_ft=5000.0)
    assert (
        decide_auto_cms(air, ThreatState(missile_launch=True), 0.0, 10.0, enabled=False).reason
        == "inactive"
    )
    assert decide_auto_cms(air, ThreatState(), 0.0, 10.0).reason == "clear"
    assert decide_auto_cms(air, ThreatState(missile_launch=True), 9.5, 10.0).reason == "cooldown"

    ir_ok = decide_auto_cms(
        air, ThreatState(ir_threat=True, flare_count=2, bearing_deg=270.0), 0.0, 10.0
    )
    assert ir_ok.action == "flare"
    assert "9 o'clock" in ir_ok.callout
    assert "break left" in ir_ok.callout
    assert "Low flares" in ir_ok.bingo_alert

    ir_empty = decide_auto_cms(air, ThreatState(ir_threat=True, flare_count=0), 0.0, 10.0)
    assert ir_empty.action == "none"
    assert "Winchester flares" in ir_empty.bingo_alert
    assert "Missile launch" in ir_empty.callout

    both_empty = decide_auto_cms(
        air, ThreatState(missile_launch=True, chaff_count=0, flare_count=0), 0.0, 10.0
    )
    assert both_empty.action == "none"
    assert "Winchester countermeasures" in both_empty.bingo_alert

    only_flare = decide_auto_cms(
        air, ThreatState(missile_launch=True, chaff_count=0, flare_count=10), 0.0, 10.0
    )
    assert only_flare.action == "flare"
    assert "Low countermeasures" in only_flare.bingo_alert

    only_chaff = decide_auto_cms(
        air, ThreatState(missile_launch=True, chaff_count=10, flare_count=0), 0.0, 10.0
    )
    assert only_chaff.action == "chaff"

    both = decide_auto_cms(
        air, ThreatState(missile_launch=True, chaff_count=20, flare_count=20), 0.0, 10.0
    )
    assert both.action == "both"
    assert both.bingo_alert == ""

    assert decide_auto_cms(air, ThreatState(radar_lock=True), 8.0, 10.0).reason == "cooldown"
    lock_empty = decide_auto_cms(air, ThreatState(radar_lock=True, chaff_count=0), 0.0, 10.0)
    assert lock_empty.action == "none"
    assert "Winchester chaff" in lock_empty.bingo_alert

    lock_low = decide_auto_cms(
        air, ThreatState(radar_lock=True, chaff_count=3, bearing_deg=30.0), 0.0, 10.0
    )
    assert lock_low.action == "chaff"
    assert "turn left to notch" in lock_low.callout
    assert "Low chaff" in lock_low.bingo_alert


def test_universal_virtual_rio_profile_and_evasion_geometry() -> None:
    air = FlightContext(airborne=True, altitude_agl_ft=5000.0, heading_deg=0.0)
    adv_only = CombatBrainProfile(auto_dispense=False, evasion_callouts=True)
    adv_l = decide_auto_cms(
        air, ThreatState(missile_launch=True, bearing_deg=60.0), 0.0, 10.0, profile=adv_only
    )
    assert adv_l.action == "none"
    assert adv_l.reason == "advisory"
    assert "break right" in adv_l.callout
    adv_k = decide_auto_cms(
        air, ThreatState(radar_lock=True, bearing_deg=330.0), 0.0, 10.0, profile=adv_only
    )
    assert adv_k.action == "none"
    assert "turn right to notch" in adv_k.callout
    plain = CombatBrainProfile(evasion_callouts=False)
    d_plain_l = decide_auto_cms(air, ThreatState(missile_launch=True), 0.0, 10.0, profile=plain)
    assert d_plain_l.callout.startswith("Missile launch!")
    d_plain_k = decide_auto_cms(air, ThreatState(radar_lock=True), 0.0, 10.0, profile=plain)
    assert d_plain_k.callout.startswith("Spiked!")

    no_hdg = FlightContext(airborne=True, heading_deg=None)
    assert advise_evasion(air, ThreatState()) == ""
    assert advise_evasion(air, ThreatState(missile_launch=True)) == "defend!"
    assert "12 o'clock" in advise_evasion(air, ThreatState(missile_launch=True, bearing_deg=5.0))
    assert "6 o'clock" in advise_evasion(air, ThreatState(missile_launch=True, bearing_deg=175.0))
    assert "break right" in advise_evasion(air, ThreatState(missile_launch=True, bearing_deg=60.0))
    assert "break left" in advise_evasion(air, ThreatState(missile_launch=True, bearing_deg=300.0))
    hdg90 = FlightContext(airborne=True, heading_deg=90.0)
    compass_thr = ThreatState(missile_launch=True, bearing_deg=150.0, bearing_frame="compass")
    assert advise_evasion(hdg90, compass_thr) == "2 o'clock — break right!"
    assert advise_evasion(no_hdg, compass_thr) == "defend!"
    assert advise_evasion(air, ThreatState(radar_lock=True)) == "check six and notch!"
    assert "hold the notch" in advise_evasion(air, ThreatState(radar_lock=True, bearing_deg=90.0))
    assert "turn left to notch" in advise_evasion(
        air, ThreatState(radar_lock=True, bearing_deg=30.0)
    )
    assert "turn left to notch" in advise_evasion(
        air, ThreatState(radar_lock=True, bearing_deg=240.0)
    )
    assert "turn right to notch" in advise_evasion(
        air, ThreatState(radar_lock=True, bearing_deg=330.0)
    )
    assert "turn right to notch" in advise_evasion(
        air, ThreatState(radar_lock=True, bearing_deg=135.0)
    )


def test_assists_formatting_and_dcs_parsing() -> None:
    full_txt = format_flight_context(
        FlightContext(
            airborne=True,
            ias_kt=400.0,
            altitude_agl_ft=12000.0,
            heading_deg=90.0,
            gear_down=False,
            speedbrake_out=True,
            gun_rounds=510,
            missiles=2,
            stores="2x AIM-120C",
            chaff=30,
            flare=30,
            cockpit_notes=("DED: A-A",),
        ),
        ThreatState(radar_lock=True, bearing_deg=45.0),
        "1 hostile 10 nm",
    )
    assert "AIRBORNE" in full_txt
    assert "gear UP" in full_txt
    assert "speedbrake OUT" in full_txt
    assert "2x AIM-120C" in full_txt
    assert "RADAR LOCK 2 o-clock, rel 045" in full_txt
    assert "DED: A-A" in full_txt

    min_txt = format_flight_context(
        FlightContext(airborne=False, gear_down=True, speedbrake_out=False, chaff=10)
    )
    assert "ON GROUND" in min_txt
    assert "gear DOWN" in min_txt
    assert "speedbrake IN" in min_txt
    assert "10 chaff / ? flare" in min_txt

    ctx, thr = parse_dcs_flight_context(
        {
            "aircraft": "F-16C_50",
            "session": "s1",
            "paused": "false",
            "multiplayer": "false",
            "flight.ias_mps": "180.0",
            "flight.altitude_agl_m": "1000.0",
            "flight.self.Heading": "1.5707963",
            "flight.mechanical.gear.value": "0.0",
            "flight.mechanical.speedbrakes.value": "0.5",
            "flight.payload.gun_rounds": "510",
            "flight.payload.missiles": "0",
            "flight.payload.stores": "none",
            "flight.snares.chaff": "60",
            "flight.snares.flare": "bad",
            "flight.threat.radar_lock": "true",
            "flight.threat.missile_launch": "false",
            "flight.threat.bearing_deg": "nan",
            "flight.threat.emitters": "inf",
        }
    )
    assert ctx.airborne is True
    assert ctx.gun_rounds == 510
    assert ctx.missiles == 0
    assert ctx.chaff == 60
    assert ctx.flare is None
    assert ctx.speedbrake_out is True
    assert thr.radar_lock is True
    assert thr.bearing_deg is None
    assert thr.emitters == 0
    # Carrier-deck safety: stationary jet at ~66 ft ASL with gear down is NOT airborne.
    deck_ctx, _ = parse_dcs_flight_context(
        {
            "aircraft": "FA-18C_hornet",
            "session": "s2",
            "flight.ias_mps": "0.0",
            "flight.altitude_agl_m": "20.0",
            "flight.mechanical.gear.value": "1.0",
        }
    )
    assert deck_ctx.airborne is False
    launch_ctx, _ = parse_dcs_flight_context(
        {
            "aircraft": "FA-18C_hornet",
            "session": "s2",
            "flight.ias_mps": "70.0",
            "flight.altitude_agl_m": "20.0",
            "flight.mechanical.gear.value": "1.0",
        }
    )
    assert launch_ctx.airborne is True


class _FakeSimPlugin:
    sim_id = "bms"
    display_name = "Fake BMS"

    def __init__(self, state: tuple[FlightContext, ThreatState] | None) -> None:
        self._state = state
        self.dispensed: list[str] = []

    def detect_install(self) -> Path | None:
        return None

    def is_running(self) -> bool:
        return self._state is not None

    def read_state(self) -> tuple[FlightContext, ThreatState] | None:
        return self._state

    def list_controls(
        self, query: str = "", limit: int = 25, *, allow_destructive: bool = False
    ) -> list[dict[str, Any]]:
        return []

    def execute_control(
        self, name: str, value: Any = None, *, allow_destructive: bool = False
    ) -> str:
        return "ok"

    def dispense_cms(self, action: Any, threat: ThreatState) -> str:
        self.dispensed.append(str(action))
        return "sent"


def test_sim_registry_and_dcs_cms_picker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sim_registry.clear_plugin_cache()
    assert sim_registry.available_sim_ids() == ("dcs", "bms", "nuclear_option")
    assert sim_registry.load_plugin("dcs") is None

    real_import = importlib.import_module

    def fail_opt(name: str, package: str | None = None) -> Any:
        if name == "dcsctl.sims.bms":
            raise ImportError("missing optional sim")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", fail_opt)
    assert sim_registry.load_plugin("bms") is None
    monkeypatch.setattr(
        sim_registry,
        "SIM_INSTALL_SPECS",
        {
            "bms": ((str(tmp_path / "missing_bms"), "User/Config"),),
            "nuclear_option": ((str(tmp_path / "no_dir"), "NuclearOption.exe"),),
        },
    )
    (tmp_path / "no_dir").mkdir()
    (tmp_path / "no_dir" / "NuclearOption.exe").write_bytes(b"")
    detected = sim_registry.detect_installed_sims(tmp_path)
    assert detected["dcs"] == tmp_path
    assert detected["bms"] is None
    assert detected["nuclear_option"] == tmp_path / "no_dir"
    assert sim_registry.active_optional_sim(("dcs", "bms")) is None

    monkeypatch.setattr(importlib, "import_module", real_import)
    # Cached plugin instance is reused across load_plugin calls.
    first_bms = sim_registry.load_plugin("bms")
    assert first_bms is not None
    assert sim_registry.load_plugin("bms") is first_bms
    sim_registry.clear_plugin_cache()
    air_ctx = FlightContext(
        sim="bms", aircraft="F-16C_50", session="bms-1", airborne=True, altitude_agl_ft=4000.0
    )
    launch_thr = ThreatState(missile_launch=True, bearing_deg=90.0, chaff_count=3, flare_count=3)
    plugin_none: Any = _FakeSimPlugin(None)
    plugin_live: Any = _FakeSimPlugin((air_ctx, launch_thr))
    monkeypatch.setattr(
        sim_registry,
        "load_plugin",
        lambda sid: plugin_live if sid == "bms" else plugin_none,
    )
    active = sim_registry.active_optional_sim(("dcs", "nuclear_option", "bms"))
    assert active is not None
    assert active[0] is plugin_live

    assert auto_cms.pick_dcs_cms_command(tmp_path, "F-16C_50", "none") is None
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: ())
    assert auto_cms.pick_dcs_cms_command(tmp_path, "F-16C_50", "flare") is None
    # F/A-18C: Forward = Chaff, Aft = Flare; non-dispense/destructive controls filtered out.
    hornet_chaff = Tool(
        "native", "hc", "bind", "Dispense Switch - Forward(CHAFF)/Center", "CMS", ""
    )
    hornet_flare = Tool("native", "hf", "bind", "Dispense Switch - Aft(FLARE)/Center", "CMS", "")
    fc3_rel = Tool("native", "rel", "bind", "Countermeasures Release", "CMS", "")
    bad_off = Tool("native", "off", "bind", "Chaff Power Switch - OFF", "CMS", "")
    bad_jett = Tool("native", "jet", "bind", "ECM Jettison Chaff", "CMS", "")
    unrelated_t = Tool("native", "gr", "bind", "Landing Gear Down", "Gear", "")
    monkeypatch.setattr(
        dcs_tools, "commands", lambda *_a: (bad_off, bad_jett, hornet_chaff, hornet_flare)
    )
    assert auto_cms.pick_dcs_cms_command(tmp_path, "FA-18C_hornet", "chaff") == (
        dcs_tools.command_id(hornet_chaff),
        hornet_chaff.label,
    )
    assert auto_cms.pick_dcs_cms_command(tmp_path, "FA-18C_hornet", "flare") == (
        dcs_tools.command_id(hornet_flare),
        hornet_flare.label,
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (bad_off, fc3_rel))
    assert auto_cms.pick_dcs_cms_command(tmp_path, "F-15C", "both") == (
        dcs_tools.command_id(fc3_rel),
        fc3_rel.label,
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (bad_off, unrelated_t))
    assert auto_cms.pick_dcs_cms_command(tmp_path, "F-16C_50", "flare") is None


def test_auto_cms_controller_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    both_t = Tool("native", "bth", "bind", "Chaff/Flare Dispense Button", "CMS", "")
    unrelated_t = Tool("native", "gr", "bind", "Landing Gear Down", "Gear", "")

    assert auto_cms.read_dcs_state("") is None
    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", lambda _p: int((100.0 - 10.0) * 1e9))
    assert auto_cms.read_dcs_state(str(tmp_path), now=100.0) is None
    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", MagicMock(side_effect=OSError("missing")))
    assert auto_cms.read_dcs_state(str(tmp_path), now=100.0) is None
    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", lambda _p: int(100.0 * 1e9))
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: {"aircraft": "", "session": ""})
    assert auto_cms.read_dcs_state(str(tmp_path), now=100.0) is None
    monkeypatch.setattr(
        dcs_runtime,
        "bridge_status",
        lambda _p: {
            "aircraft": "F-16C_50",
            "session": "dcs-1",
            "flight.altitude_agl_m": "500",
            "flight.threat.missile_launch": "true",
            "flight.snares.chaff": "10",
            "flight.snares.flare": "10",
        },
    )
    dcs_res = auto_cms.read_dcs_state(str(tmp_path), now=100.0)
    assert dcs_res is not None
    assert dcs_res[0].aircraft == "F-16C_50"

    ctrl = auto_cms.AutoCmsController()
    stop = threading.Event()
    assert ctrl.step(ChatSettings(cockpit_commands=False), stop) is None
    settings_dcs = ChatSettings(
        cockpit_commands=True, dcs_dir=str(tmp_path), auto_countermeasures=True
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (both_t,))
    executed: list[str] = []

    def fake_exec(_s: Any, cid: str, *_rest: Any) -> str:
        executed.append(cid)
        return "ok"

    monkeypatch.setattr(dcs_tools, "execute", fake_exec)
    dec = ctrl.step(settings_dcs, stop, now=10.0, wall_now=100.0)
    assert dec is not None
    assert dec.action == "both"
    assert executed == [dcs_tools.command_id(both_t)]
    assert ctrl.step(settings_dcs, stop, now=10.5, wall_now=100.0) is None

    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (unrelated_t,))
    adv_no_cms = ctrl.step(settings_dcs, stop, now=20.0, wall_now=100.0)
    assert adv_no_cms is not None
    assert adv_no_cms.reason == "advisory"
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (both_t,))
    monkeypatch.setattr(dcs_tools, "execute", MagicMock(side_effect=DcsctlError("busy")))
    adv_err = ctrl.step(settings_dcs, stop, now=25.0, wall_now=100.0)
    assert adv_err is not None
    assert adv_err.reason == "advisory"
    assert "Countermeasures out!" not in adv_err.callout
    assert "Flares out!" not in adv_err.callout
    assert "Chaff out!" not in adv_err.callout


def test_auto_cms_optional_sim_winchester_and_advisory_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctrl = auto_cms.AutoCmsController()
    stop = threading.Event()
    air_ctx = FlightContext(
        sim="bms", aircraft="F-16C_50", session="bms-1", airborne=True, altitude_agl_ft=4000.0
    )
    plugin_live = _FakeSimPlugin(
        (air_ctx, ThreatState(missile_launch=True, chaff_count=3, flare_count=3))
    )
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _e: (
            (plugin_live, plugin_live._state[0], plugin_live._state[1])
            if plugin_live._state is not None
            else None
        ),
    )
    settings_opt = ChatSettings(
        cockpit_commands=True, dcs_dir="", auto_countermeasures=True, enabled_sims=("dcs", "bms")
    )
    dec_opt = ctrl.step(settings_opt, stop, now=30.0)
    assert dec_opt is not None
    assert plugin_live.dispensed == ["both"]
    plugin_live._state = (air_ctx, ThreatState(missile_launch=True, chaff_count=0, flare_count=0))
    w_mid = ctrl.step(settings_opt, stop, now=35.0)
    assert w_mid is not None
    assert w_mid.callout != ""
    assert w_mid.bingo_alert == ""
    bingo = ctrl.step(settings_opt, stop, now=50.0)
    assert bingo is not None
    assert "Winchester" in bingo.bingo_alert
    plugin_live._state = (air_ctx, ThreatState())
    assert ctrl.step(settings_opt, stop, now=55.0) is None
    # Advisory-only profile (no dispense, no bingo alert) still delivers RIO evasion callout.
    plugin_live._state = (air_ctx, ThreatState(radar_lock=True, bearing_deg=30.0))
    adv_only_res = ctrl.step(
        settings_opt, stop, now=60.0, profile=CombatBrainProfile(auto_dispense=False)
    )
    assert adv_only_res is not None
    assert adv_only_res.callout != ""
    assert adv_only_res.bingo_alert == ""
    monkeypatch.setattr(
        auto_cms,
        "decide_auto_cms",
        lambda *_a, **_k: AssistDecision(action="none", callout="", bingo_alert="Winchester!"),
    )
    assert ctrl.step(settings_opt, stop, now=70.0) is not None
    monkeypatch.setattr(
        auto_cms,
        "decide_auto_cms",
        lambda *_a, **_k: AssistDecision(action="both", callout="", reason="missile_launch"),
    )
    monkeypatch.setattr(plugin_live, "dispense_cms", MagicMock(side_effect=DcsctlError("err")))
    assert ctrl.step(settings_opt, stop, now=80.0) is None
    monkeypatch.setattr(auto_cms, "decide_auto_cms", decide_auto_cms)
    plugin_live._state = None
    assert ctrl.step(settings_opt, stop, now=90.0) is None


def test_tts_backend_factory_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert tts.default_kokoro_dir() == tmp_path / "dcsctl" / "models" / "kokoro"
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert tts.default_kokoro_dir().name == "kokoro"
    assert isinstance(tts.create_speech_backend("sapi", radio_effect=False), tts.WindowsSapiBackend)
    monkeypatch.setattr("sys.platform", "win32")
    sf = tts.create_speech_backend("sapi_female", radio_effect=True, speed=1.1, profile="intercom")
    assert isinstance(sf, tts.WindowsSapiBackend)
    assert sf.female is True
    kb_factory = tts.create_speech_backend("af_nova", radio_effect=True, model_dir=tmp_path)
    assert isinstance(kb_factory, tts.KokoroBackend)
    assert kb_factory.voice == "af_nova"


def test_kokoro_tts_backend_and_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fallback_spoken: list[str] = []

    class FakeFallback:
        def speak(self, text: str) -> None:
            fallback_spoken.append(text)

    kb = tts.KokoroBackend(
        "af_heart", radio_effect=True, model_dir=tmp_path, fallback=FakeFallback()
    )
    kb.speak("   ")
    assert fallback_spoken == []
    kb.speak("No assets yet")
    assert fallback_spoken == ["No assets yet"]

    (tmp_path / "kokoro-v1.0.int8.onnx").write_bytes(b"onnx")
    (tmp_path / "voices-v1.0.bin").write_bytes(b"voices")
    played: list[tuple[Any, int, bool]] = []

    class FakeSamples:
        def __mul__(self, _other: float) -> FakeSamples:
            return self

        def astype(self, _dtype: str) -> FakeSamples:
            return self

        def tobytes(self) -> bytes:
            return b"\x00\x00" * 100

    class FakeKokoro:
        def __init__(self, m: str, v: str) -> None:
            self.paths = (m, v)

        def create(self, text: str, *, voice: str, speed: float, lang: str) -> tuple[Any, int]:
            return FakeSamples(), 24000

    fake_kokoro = types.SimpleNamespace(Kokoro=FakeKokoro)
    fake_np = types.SimpleNamespace(clip=lambda s, _lo, _hi: s, frombuffer=lambda b, dtype="": b)
    fake_sd = types.SimpleNamespace(
        play=lambda data, *, samplerate, blocking, **_kw: played.append(
            (data, samplerate, blocking)
        ),
        stop=lambda: None,
    )
    real_import = importlib.import_module

    def mock_import(name: str, package: str | None = None) -> Any:
        if name == "kokoro_onnx":
            return fake_kokoro
        if name == "numpy":
            return fake_np
        if name == "sounddevice":
            return fake_sd
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", mock_import)
    assert kb.warm() is True
    kb.speak("Fox three!")
    kb.speak("Fox three!")  # LRU cache hit
    kb.speak("Splash one!")
    assert len(played) == 3
    assert played[0][1] == 24000
    assert played[0][2] is False
    kb.interrupt()
    assert kb._cancel.is_set()

    kb_clean = tts.KokoroBackend(
        "af_sky", radio_effect=False, model_dir=tmp_path, fallback=FakeFallback()
    )
    kb_clean.speak("Clear audio")
    assert len(played) == 4

    def fail_kokoro(name: str, package: str | None = None) -> Any:
        if name == "kokoro_onnx":
            raise ImportError("no kokoro")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", fail_kokoro)
    kb_clean.speak("Fallback after import error")
    assert fallback_spoken[-1] == "Fallback after import error"


def test_cockpit_ops_highlight_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(InvalidInputError):
        cockpit_ops.highlight_switch(tmp_path, "   ")
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-16C_50", "session": "s1"})
    monkeypatch.setattr(dcs_runtime, "find_install", MagicMock(side_effect=DcsctlError("none")))
    switches = (ClickableSwitch(element_name="PNT_404", hint="HMCS Symbology Knob"),)
    monkeypatch.setattr(highlight, "load_aircraft_clickable", lambda *_a: switches)
    boxed: list[str] = []

    def fake_send_hi(_p: Path, _i: int, elem: str) -> int:
        boxed.append(elem)
        return 1

    monkeypatch.setattr(highlight, "send_highlight", fake_send_hi)
    monkeypatch.setattr(
        dcs_tools,
        "search_bindings",
        lambda *_a, **_k: {"controls": [{"label": "HMCS", "bindings": ["RAlt+H"]}]},
    )
    msg = cockpit_ops.highlight_switch(tmp_path, "HMCS")
    assert "PNT_404" in msg
    assert "RAlt+H" in msg
    assert boxed == ["PNT_404"]
    monkeypatch.setattr(
        dcs_tools,
        "identity",
        lambda _p: {"aircraft": "F-16C_50", "session": "s1", "multiplayer": "true"},
    )
    assert "multiplayer" in cockpit_ops.highlight_switch(tmp_path, "HMCS").lower()
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-16C_50", "session": "s1"})
    assert "controls: HMCS: RAlt+H" in cockpit_ops.highlight_switch(tmp_path, "unmatched")

    monkeypatch.setattr(highlight, "load_aircraft_clickable", lambda *_a: ())
    msg_bind = cockpit_ops.highlight_switch(tmp_path, "radar")
    assert "controls: HMCS: RAlt+H" in msg_bind
    monkeypatch.setattr(dcs_tools, "search_bindings", lambda *_a, **_k: {"controls": []})
    assert "No 3D switch or binding match" in cockpit_ops.highlight_switch(tmp_path, "xyz")


def test_cockpit_ops_live_flight_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", lambda _p: int((time.time() - 30.0) * 1e9))
    assert cockpit_ops.live_flight_context(tmp_path) == ""
    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", MagicMock(side_effect=OSError("nope")))
    assert cockpit_ops.live_flight_context(tmp_path) == ""
    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", lambda _p: int(time.time() * 1e9))
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: {"aircraft": "", "session": ""})
    assert cockpit_ops.live_flight_context(tmp_path) == ""

    status = {
        "aircraft": "F-16C_50",
        "session": "s1",
        "flight.ias_mps": "180.0",
        "flight.altitude_agl_m": "1000.0",
        "flight.self.Position.x": "0.0",
        "flight.self.Position.z": "0.0",
        "flight.self.Heading": "0.0",
        "flight.payload.gun_rounds": "510",
        "flight.payload.missiles": "0",
    }
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: status)
    assert "510 gun rounds" in cockpit_ops.live_flight_context(tmp_path)

    dcsctl_dir = tmp_path / "dcsctl"
    dcsctl_dir.mkdir(parents=True)
    (dcsctl_dir / "tactical.tsv").write_text(
        "1\ts1\t10.0\n"
        "PLAYER\t2\n"
        "CONTACT\tBandit1\tF-4E\t1\t18520\t3000\t0\t0\t0\t0\n"
        "AIRBASE\tKutaisi\t2\t9260\t50\t0\n",
        encoding="utf-8",
    )
    ctx_with_tac = cockpit_ops.live_flight_context(tmp_path)
    assert "Nearest friendly: Kutaisi" in ctx_with_tac
    assert "F-4E" in ctx_with_tac
    # Stale tactical.tsv (> 30s model_time drift) is ignored cleanly.
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: {**status, "model_time": "200.0"})
    assert "Nearest friendly" not in cockpit_ops.live_flight_context(tmp_path)
    monkeypatch.setattr(
        dcs_runtime, "bridge_status", lambda _p: {**status, "flight.self.Heading": "nan"}
    )
    assert "Nearest friendly" not in cockpit_ops.live_flight_context(tmp_path)
    monkeypatch.setattr(
        dcs_runtime, "bridge_status", lambda _p: {**status, "flight.self.Heading": ""}
    )
    assert "Nearest friendly" not in cockpit_ops.live_flight_context(tmp_path)
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: status)
    (dcsctl_dir / "tactical.tsv").write_text("1\tother-sess\t10.0\n", encoding="utf-8")
    assert "Nearest friendly" not in cockpit_ops.live_flight_context(tmp_path)
    from dcsctl.adapters import world_state  # noqa: PLC0415

    monkeypatch.setattr(world_state, "parse_tactical_tsv", MagicMock(side_effect=ValueError("bad")))
    assert "510 gun rounds" in cockpit_ops.live_flight_context(tmp_path)


def test_probe_openrouter_key_profiles_slash_and_traces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert launcher.probe_openrouter_key("").status == "info"

    class FakeResp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return self._payload

    def fake_opener(payload: bytes | Exception) -> Any:
        def open_fn(*_a: Any, **_k: Any) -> FakeResp:
            if isinstance(payload, Exception):
                raise payload
            return FakeResp(payload)

        return types.SimpleNamespace(open=open_fn)

    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_a: fake_opener(b'{"data":{"limit_remaining":42.5,"is_free_tier":false}}'),
    )
    ok = launcher.probe_openrouter_key("sk-test")
    assert ok.status == "ok"
    assert "$42.50 remaining" in ok.detail
    assert "paid" in ok.detail

    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_a: fake_opener(b'{"data":{"limit_remaining":true,"is_free_tier":true}}'),
    )
    free_ok = launcher.probe_openrouter_key("sk-free")
    assert free_ok.status == "ok"
    assert "free tier" in free_ok.detail
    assert "active" in free_ok.detail

    for code, expect in ((401, "HTTP 401"), (500, "HTTP 500")):
        err = urllib.error.HTTPError(
            "https://openrouter.ai", code, "err", email.message.Message(), None
        )
        monkeypatch.setattr(urllib.request, "build_opener", lambda *_a, e=err: fake_opener(e))
        res = launcher.probe_openrouter_key("sk-bad")
        assert res.status == "fail"
        assert expect in res.detail

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a: fake_opener(OSError("offline")))
    assert launcher.probe_openrouter_key("sk-net").status == "info"


def test_profiles_cli_probe_slash_assist_and_traces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("DCSCTL_PROFILE", raising=False)
    assert chat_store.default_home() == tmp_path / "dcsctl" / "chat"
    assert chat_store.default_home("dev") == tmp_path / "dcsctl" / "dev"
    monkeypatch.setenv("DCSCTL_PROFILE", "dev")
    assert chat_store.default_home() == tmp_path / "dcsctl" / "dev"
    with pytest.raises(ValueError, match="Unknown Joker profile"):
        chat_store.default_home("staging")
    monkeypatch.delenv("DCSCTL_PROFILE", raising=False)

    monkeypatch.setattr(launcher, "dcs_running", lambda: False)
    monkeypatch.setattr(launcher, "preflight", lambda *_a, **_k: [])
    monkeypatch.setattr(
        launcher,
        "probe_openrouter_key",
        lambda _k: launcher.LaunchCheck(name="OpenRouter auth", status="ok", detail="valid"),
    )
    assert chat_cli.main(["--home", str(tmp_path / "h"), "up", "--check", "--probe-auth"]) == 0
    monkeypatch.setenv("DCSCTL_PROFILE", "bogus")
    assert chat_cli.main(["up", "--check"]) == 1
    monkeypatch.delenv("DCSCTL_PROFILE", raising=False)

    store = ChatStore(tmp_path / "s")
    cid = store.new_chat()
    stop = threading.Event()
    # /assist works even without a DCS profile configured (BMS / Nuclear Option users).
    assert store.settings().auto_countermeasures is False
    assert "enabled" in (slash_commands.reply(store, cid, "/assist cms on", stop) or "")
    assert store.settings().auto_countermeasures is True
    off_msg = slash_commands._offline_slash(store, tmp_path, cid, "/assist cms off", stop) or ""
    assert "disabled" in off_msg
    assert store.settings().auto_countermeasures is False
    st_msg = slash_commands._offline_slash(store, tmp_path, cid, "/assist", stop) or ""
    assert "OFF" in st_msg
    on_msg = slash_commands._offline_slash(store, tmp_path, cid, "/assist cms on", stop) or ""
    assert "enabled" in on_msg
    assert store.settings().auto_countermeasures is True

    assert trace_store.recent_traces(store) == []
    r1 = trace_store.record_trace(store, cid, "F-16C_50", "s1", "cloud", "lock him", "sent")
    r2 = trace_store.record_trace(store, cid, "F-16C_50", "s1", "slash", "/assist", "ok")
    rows = trace_store.recent_traces(store, limit=1)
    assert len(rows) == 1
    assert rows[0]["id"] == r2
    assert len(trace_store.recent_traces(store, limit=10)) == 2
    assert r1 != r2


@pytest.mark.anyio
async def test_mcp_new_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=False))
    server = mcp_server.create_server(store)
    with pytest.raises(Exception, match="Enable cockpit commands"):
        await server.call_tool("spawn_aircraft", {"aircraft": "F-4E"})
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    monkeypatch.setattr(tactical, "spawn_aircraft", lambda *_a: "Spawned F-4E")
    seen_hl: dict[str, Any] = {}
    seen_sc: dict[str, Any] = {}

    def _fake_hl(_p: Path, q: str, **kw: Any) -> str:
        seen_hl["query"] = q
        seen_hl.update(kw)
        return "Boxed HMCS"

    def _fake_sc(_p: Path, ac: str, **kw: Any) -> dict[str, Any]:
        seen_sc["aircraft"] = ac
        seen_sc.update(kw)
        return {"aircraft": ac, "path": "test.miz"}

    monkeypatch.setattr(cockpit_ops, "highlight_switch", _fake_hl)
    monkeypatch.setattr(cockpit_ops, "build_scenario", _fake_sc)
    monkeypatch.setattr(cockpit_ops, "live_flight_context", lambda *_a: "Flight state: AIRBORNE.")
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda _e: None)
    monkeypatch.setattr(chat_backend, "respond", lambda *_a: "Copy.")
    assert await server.call_tool("spawn_aircraft", {"aircraft": "F-4E"})
    assert await server.call_tool("highlight_switch", {"query": "HMCS"})
    assert seen_hl["enabled_sims"] == store.settings().enabled_sims
    assert await server.call_tool(
        "build_scenario",
        {
            "aircraft": "FA-18C_hornet",
            "weather": "overcast",
            "situation": "carrier_launch",
            "use_carrier": True,
            "seed": 7,
        },
    )
    assert seen_sc["weather"] == "overcast"
    assert seen_sc["situation"] == "carrier_launch"
    assert seen_sc["use_carrier"] is True
    assert seen_sc["seed"] == 7
    assert await server.call_tool("flight_context", {})
    assert await server.call_tool("recent_traces", {"limit": 5})
    assert await server.call_tool("ask_joker", {"text": "status"})
    store.save_settings(store.settings().model_copy(update={"router": "relay"}))
    with pytest.raises(Exception, match="not relay"):
        await server.call_tool("ask_joker", {"text": "status"})
    store.save_settings(store.settings().model_copy(update={"router": "catalogue"}))
    fake_plug = types.SimpleNamespace(sim_id="bms")
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _e: (fake_plug, FlightContext(sim="bms"), ThreatState()),
    )
    assert await server.call_tool("flight_context", {})


def test_sim_assistant_multistep_ops_and_context_grounding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    cid = store.new_chat()
    stop = threading.Event()
    monkeypatch.setattr(tactical, "spawn_aircraft", lambda *_a: "Spawned F-4E")
    monkeypatch.setattr(cockpit_ops, "highlight_switch", lambda *_a, **_k: "Boxed HMCS")
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-16C_50",
            "session": "s1",
            "commands": [
                {"id": "dgft", "label": "DGFT Override", "interface": "bind", "unavailable": ""},
                {"id": "tms_r", "label": "TMS Right", "interface": "bind", "unavailable": ""},
                {"id": "gear", "label": "Gear Down", "interface": "bind", "unavailable": ""},
            ],
        },
    )
    monkeypatch.setattr(dcs_tools, "get_workflow", lambda *_a: None)
    monkeypatch.setattr(dcs_tools, "execute", lambda _s, cmd_id, *_a, **_kw: f"sent:{cmd_id}")

    def inv(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
            ],
        }

    seq2 = iter(
        [
            inv("execute_command", {"command_id": "dgft", "value": None, "more_steps": True}),
            inv("execute_command", {"command_id": "tms_r", "value": None, "more_steps": False}),
        ]
    )
    monkeypatch.setattr(agent, "_complete", lambda *_a: next(seq2))
    assert agent.reply(store, cid, "dogfight and lock", "key", stop) == "sent:dgft -> sent:tms_r"

    seq3 = iter(
        [
            inv("execute_command", {"command_id": "dgft", "value": None, "more_steps": True}),
            inv("execute_command", {"command_id": "tms_r", "value": None, "more_steps": True}),
            inv("execute_command", {"command_id": "gear", "value": None, "more_steps": True}),
        ]
    )
    monkeypatch.setattr(agent, "_complete", lambda *_a: next(seq3))
    assert (
        agent.reply(store, cid, "chain three", "key", stop)
        == "sent:dgft -> sent:tms_r -> sent:gear"
    )

    monkeypatch.setattr(agent, "_complete", lambda *_a: inv("set_auto_cms", {"enabled": False}))
    assert "disabled" in agent.reply(store, cid, "turn off auto cms", "key", stop)
    assert store.settings().auto_countermeasures is False
    monkeypatch.setattr(agent, "_complete", lambda *_a: inv("highlight_switch", {"query": "HMCS"}))
    assert "Boxed HMCS" in agent.reply(store, cid, "where is HMCS", "key", stop)
    monkeypatch.setattr(agent, "_complete", lambda *_a: inv("spawn_aircraft", {"aircraft": "F-4E"}))
    assert "Spawned F-4E" in agent.reply(store, cid, "spawn an F-4E", "key", stop)

    s = store.settings()
    with pytest.raises(ValueError, match="boolean"):
        agent._ops_tool(store, s, "set_auto_cms", {"enabled": "yes"}, stop)
    with pytest.raises(ValueError, match="query"):
        agent._ops_tool(store, s, "highlight_switch", {"query": ""}, stop)
    store.save_settings(s.model_copy(update={"cockpit_commands": False}))
    with pytest.raises(ValueError, match="Enable cockpit"):
        agent._ops_tool(store, store.settings(), "spawn_aircraft", {"aircraft": "F-4E"}, stop)


def test_sim_assistant_context_grounding_and_airborne_brakes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    cid = store.new_chat()
    stop = threading.Event()
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-16C_50",
            "session": "s1",
            "commands": [
                {"id": "dgft", "label": "DGFT Override", "interface": "bind", "unavailable": ""},
                {
                    "id": "spd",
                    "label": "SPD BRK Switch - EXTEND",
                    "interface": "bind",
                    "unavailable": "",
                },
                {
                    "id": "whl",
                    "label": "Wheel Brake - ON/OFF",
                    "interface": "bind",
                    "unavailable": "",
                },
            ],
        },
    )
    monkeypatch.setattr(dcs_tools, "get_workflow", lambda *_a: None)
    monkeypatch.setattr(dcs_tools, "execute", lambda _s, cmd_id, *_a, **_kw: f"sent:{cmd_id}")

    def inv(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
            ],
        }

    monkeypatch.setattr(
        cockpit_ops,
        "live_flight_context",
        lambda *_a: "Flight state: AIRBORNE, 350 kt IAS.\nStores: 510 gun rounds, 0 missiles.",
    )
    monkeypatch.setattr(agent, "_complete", lambda *_a: {"content": "Negative, 0 missiles."})
    assert (
        agent.reply(store, cid, "do I have any missiles?", "key", stop) == "Negative, 0 missiles."
    )
    seen_q: list[str] = []
    orig_list = dcs_tools.list_commands

    def spy_list(p: Path, q: str) -> dict[str, Any]:
        seen_q.append(q)
        return orig_list(p, q)

    monkeypatch.setattr(dcs_tools, "list_commands", spy_list)
    found: dict[str, tuple[str, str, str, str]] = {}
    ctx_sys, _ = agent._request_context(store.settings(), "brakes", found)
    assert seen_q[-1] == "speed brake"
    assert "spd" in found
    assert "whl" not in found
    assert "Wheel Brake" not in ctx_sys
    # Step 1 executes with more_steps=True then finishes via answer("Done.") without false refusal.
    seq_ans = iter(
        [
            inv("execute_command", {"command_id": "dgft", "value": None, "more_steps": True}),
            inv("answer", {"message": "Done."}),
        ]
    )
    monkeypatch.setattr(agent, "_complete", lambda *_a: next(seq_ans))
    assert agent.reply(store, cid, "dogfight mode", "key", stop) == "sent:dgft -> Done."

    # Compound unobserved live-state query and parking brake do not bypass grounding.
    monkeypatch.setattr(agent, "_complete", lambda *_a: {"content": "You have 4000 lbs of fuel."})
    assert "not observed" in agent.reply(store, cid, "how much fuel do I have?", "key", stop)
    assert "not observed" in agent.reply(store, cid, "do I have missiles and fuel?", "key", stop)
    assert "not observed" in agent.reply(store, cid, "is my parking brake on?", "key", stop)
    # live_flight_context error is gracefully swallowed when building request context.
    monkeypatch.setattr(cockpit_ops, "live_flight_context", MagicMock(side_effect=OSError("io")))
    monkeypatch.setattr(agent, "_complete", lambda *_a: {"content": "Standing by."})
    assert agent.reply(store, cid, "status", "key", stop) == "Standing by."


def _mock_tk_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[chat_ui.ChatWindow, ContinuousCapture]:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(chat_ui, "prepare_taskbar", MagicMock())
    monkeypatch.setattr(chat_ui, "set_window_icon", MagicMock())
    for name in ("Tk", "Toplevel", "Listbox", "Canvas"):
        monkeypatch.setattr(tk, name, MagicMock())
    monkeypatch.setattr(tk, "StringVar", lambda **_kwargs: MagicMock())
    monkeypatch.setattr(tk, "BooleanVar", lambda **_kwargs: MagicMock(get=lambda: True))
    widgets = (
        "Frame",
        "LabelFrame",
        "Button",
        "Label",
        "Entry",
        "Combobox",
        "Checkbutton",
        "Scrollbar",
    )
    for name in (*widgets, "Style"):
        monkeypatch.setattr(ttk, name, MagicMock())
    monkeypatch.setattr(scrolledtext, "ScrolledText", MagicMock())
    monkeypatch.setattr(messagebox, "askyesno", lambda *_a, **_k: True)
    monkeypatch.setattr(messagebox, "showerror", MagicMock())
    monkeypatch.setattr(messagebox, "showinfo", MagicMock())
    monkeypatch.setattr(chat_ui, "ThreadPoolExecutor", MagicMock())
    monkeypatch.setattr(
        sim_registry,
        "detect_installed_sims",
        lambda _d: {"dcs": tmp_path, "bms": tmp_path, "nuclear_option": None},
    )
    cap = ContinuousCapture()
    win = chat_ui.ChatWindow(
        ChatStore(tmp_path),
        tmp_path,
        voice=VoiceController(),
        wake=WakeListener(cap, MagicMock()),
    )
    return win, cap


def test_chat_ui_auto_cms_echo_guard_and_settings_voice_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, cap = _mock_tk_window(tmp_path, monkeypatch)
    win.store.save_settings(
        win.store.settings().model_copy(
            update={"cockpit_commands": True, "auto_countermeasures": True}
        )
    )
    cms_future: Future[AssistDecision | None] = Future()
    win.assist_pool = MagicMock()
    win.assist_pool.submit.return_value = cms_future
    win._cms_thread = None  # type: ignore[assignment]
    win._poll_auto_cms()
    assert win.cms_job is cms_future
    win._poll_auto_cms()
    cms_future.set_result(
        AssistDecision(
            action="both", callout="Missile launch 090!", bingo_alert="Low countermeasures!"
        )
    )
    win._poll_auto_cms()
    win.status.set.assert_any_call("Missile launch 090!")  # type: ignore[attr-defined]

    win.store.save_settings(win.store.settings().model_copy(update={"voice_tts_enabled": False}))
    reply_fut: Future[str] = Future()
    reply_fut.set_result("Muted reply.")
    win.jobs = [(reply_fut, win.active, None)]
    win._poll()
    none_cms: Future[AssistDecision | None] = Future()
    none_cms.set_result(None)
    win.cms_job = none_cms
    win._poll_auto_cms()
    win._handle_cms_decision(AssistDecision(action="none", bingo_alert="Winchester chaff!"))
    win.status.set.assert_any_call("Winchester chaff!")  # type: ignore[attr-defined]
    win._handle_cms_decision(AssistDecision(action="chaff", callout="Spike 180 — chaff out!"))

    bad_cms: Future[AssistDecision | None] = Future()
    bad_cms.set_exception(RuntimeError("boom"))
    win.cms_job = bad_cms
    win._poll_auto_cms()

    win.wake.running = True
    tts_fut: Future[str] = Future()
    win.tts_job = tts_fut
    win._poll_wake()
    tts_fut.set_result("Fox three.")
    loud = b"\x00\x10" * 480
    quiet = b"\x00\x00" * 480
    for frame in [loud] * GATE_MIN_SPEECH_FRAMES + [quiet] * GATE_HANG_FRAMES:
        cap._on_audio(frame, 480, None, None)
    win._poll_wake()
    assert win.wake_job is not None  # Wake-word transcription stays hot during TTS for barge-in
    assert win._tts_echo_until > time.monotonic()
    win._close()


def test_chat_ui_wake_echo_timestamp_and_stop_error_resilience(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cap = _mock_tk_window(tmp_path, monkeypatch)
    win.wake.running = True
    win._tts_echo_until = time.monotonic() + 5.0
    prev_seg = win.wake.segmenter
    win._poll_wake()
    assert win.wake.segmenter is prev_seg  # Segmenter stays hot for hands-free 'Joker' barge-in

    win._tts_echo_until = 0.0
    base = time.monotonic() - 10.0  # Simulate slow transcription after follow-up window ended
    win.follow_up_since = base
    win.follow_up_until = base + 6.0
    seen_follow: list[bool] = []

    def _fake_submit(_fn: Any, _pcm: bytes, _m: Any, fu: bool) -> Any:
        seen_follow.append(fu)
        return MagicMock(done=lambda: False)

    monkeypatch.setattr(win.pool, "submit", _fake_submit)
    win.wake_pending.append((b"\x01\x00" * 480, base - 1.0, True))
    win._poll_wake()
    assert seen_follow == [False]
    win.wake_job = None
    win.wake_pending.append((b"\x01\x00" * 480, base + 2.0, True))
    win._poll_wake()
    assert seen_follow == [False, True]
    win.wake_job = None
    win.wake_pending.append((b"\x01\x00" * 480, base + 2.0, False))
    win._poll_wake()
    assert seen_follow == [False, True, False]
    monkeypatch.setattr(win.wake, "stop", MagicMock(side_effect=RuntimeError("portaudio")))
    win._drop_wake()
    assert win.wake_job is None
    assert not win.wake_pending
    win._close()


def test_chat_ui_settings_voice_change_and_unchanged_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cap = _mock_tk_window(tmp_path, monkeypatch)
    values = iter(
        [
            "openrouter",
            "catalogue",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            "ptt",
            "sapi",
            "F8",
            "base.en",
            "intercom",
            "1.0",
            "1.2",
            "",
            "18",
            "12",
        ]
    )
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kwargs: MagicMock(get=MagicMock(return_value=next(values)))
    )
    entries = [MagicMock() for _ in range(3)]
    for entry, text in zip(entries, ["openai/gpt-4.1-mini", "", str(tmp_path)], strict=True):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries))
    button = MagicMock()
    monkeypatch.setattr(ttk, "Button", button)
    win._settings()
    button.call_args.kwargs["command"]()
    saved = win.store.settings()
    assert saved.voice_tts_voice == "sapi"
    assert isinstance(win.speech.backend, tts.WindowsSapiBackend)
    assert set(saved.enabled_sims) == {"dcs", "bms", "nuclear_option"}
    prev_backend = win.speech.backend
    values2 = iter(
        [
            "openrouter",
            "catalogue",
            "none",
            chat_ui.CONFIRM_MODE_LABELS[True],
            "ptt",
            "sapi",
            "F8",
            "base.en",
            "intercom",
            "1.0",
            "1.2",
            "",
            "18",
            "12",
        ]
    )
    monkeypatch.setattr(
        tk, "StringVar", lambda **_kwargs: MagicMock(get=MagicMock(return_value=next(values2)))
    )
    entries2 = [MagicMock() for _ in range(3)]
    for entry, text in zip(entries2, ["openai/gpt-4.1-mini", "", str(tmp_path)], strict=True):
        entry.get.return_value = text
    monkeypatch.setattr(ttk, "Entry", MagicMock(side_effect=entries2))
    button2 = MagicMock()
    monkeypatch.setattr(ttk, "Button", button2)
    win._settings()
    button2.call_args.kwargs["command"]()
    assert win.speech.backend is prev_backend
    win._close()


def test_dark_dwm_titlebar_and_colorref_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes  # noqa: PLC0415
    import sys  # noqa: PLC0415

    from dcsctl.adapters import app_icon  # noqa: PLC0415

    assert app_icon._hex_to_colorref("#0F1113") == 0x13110F
    with pytest.raises(ValueError, match="6-digit hex"):
        app_icon._hex_to_colorref("#FFF")

    win = MagicMock()
    monkeypatch.setattr(sys, "platform", "linux")
    app_icon.apply_dark_titlebar(win, "#0F1113", "#171A1E", "#EEF2F6")
    win.update_idletasks.assert_not_called()

    monkeypatch.setattr(sys, "platform", "win32")
    # Invalid / non-int winfo_id returns cleanly without touching Win32.
    win.winfo_id.return_value = "not-an-int"
    app_icon.apply_dark_titlebar(win, "#0F1113", "#171A1E", "#EEF2F6")

    # Real integer HWND sets all 5 DWM dark chrome attributes.
    win.winfo_id.return_value = 12345
    calls: list[tuple[int, int]] = []

    def fake_dwm(hwnd: int, attr: int, _ptr: Any, _size: int) -> int:
        calls.append((hwnd, attr))
        return 0

    fake_user32 = types.SimpleNamespace(GetParent=MagicMock(return_value=99999))
    fake_dwmapi = types.SimpleNamespace(DwmSetWindowAttribute=MagicMock(side_effect=fake_dwm))
    monkeypatch.setattr(
        ctypes,
        "windll",
        types.SimpleNamespace(user32=fake_user32, dwmapi=fake_dwmapi),
        raising=False,
    )
    app_icon.apply_dark_titlebar(win, "#0F1113", "#171A1E", "#EEF2F6")
    assert len(calls) == 5
    assert all(hwnd == 99999 for hwnd, _ in calls)

    # Error path (e.g. bad hex or TclError) is suppressed cleanly.
    app_icon.apply_dark_titlebar(win, "bad", "#171A1E", "#EEF2F6")
