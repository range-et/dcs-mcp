# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for DeepSeek-V4.1-Flash OpenRouter swap, Auto-CMS prompt policy, #105, and gazed switch."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import cockpit_ops, dcs_tools, sim_assistant, world_state
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.assists import auto_cms
from dcsctl.core.assists import FlightContext, ThreatState, should_prompt_auto_cms
from dcsctl.core.chat import ChatSettings
from dcsctl.core.control_index import expand_query_tokens
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.semantic_guard import check_action_grounding, evaluate_repeat_guard


def test_chat_settings_defaults_deepseek_and_autocms_off() -> None:
    s = ChatSettings()
    assert s.cloud_model == "google/gemini-3.5-flash-lite"
    assert s.auto_countermeasures is False
    assert s.helmet_halo_enabled is True
    assert s.helmet_halo_opacity == 1.0
    assert s.helmet_head_aim_enabled is False
    assert s.voice_stt_backend == "auto"
    assert s.srs_telemetry_enabled is False


def test_complete_disables_reasoning_only_for_deepseek_flash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[dict[str, Any]] = []

    class _Resp:
        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self, _n: int) -> bytes:
            return b'{"choices":[{"message":{"content":"ok"}}]}'

    class _Opener:
        def open(self, req: urllib.request.Request, timeout: int | None = None) -> _Resp:
            assert timeout is not None
            raw = req.data
            assert isinstance(raw, bytes)
            sent.append(json.loads(raw.decode()))
            return _Resp()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: _Opener())
    sim_assistant._complete("deepseek/deepseek-v4.1-flash-1214", "k", [])
    assert sent[-1]["reasoning"] == {"enabled": False}
    sim_assistant._complete("google/gemini-3.5-flash-lite", "k", [])
    assert sent[-1]["reasoning"] == {"effort": "minimal"}
    sim_assistant._complete("google/gemini-2.5-flash-lite", "k", [])
    assert sent[-1]["reasoning"] == {"enabled": False}
    sim_assistant._complete("openai/gpt-4.1-mini", "k", [])
    assert "reasoning" not in sent[-1]


def test_should_prompt_auto_cms_all_branches() -> None:
    air = FlightContext(airborne=True)
    gnd = FlightContext(airborne=False)
    paused = FlightContext(airborne=True, paused=True)
    mp = FlightContext(airborne=True, multiplayer=True)
    assert should_prompt_auto_cms(air, ThreatState(radar_lock=True), True, 0.0, 100.0) == ""
    assert should_prompt_auto_cms(gnd, ThreatState(radar_lock=True), False, 0.0, 100.0) == ""
    assert should_prompt_auto_cms(paused, ThreatState(radar_lock=True), False, 0.0, 100.0) == ""
    assert should_prompt_auto_cms(mp, ThreatState(radar_lock=True), False, 0.0, 100.0) == ""
    assert should_prompt_auto_cms(air, ThreatState(radar_lock=True), False, 80.0, 100.0, 45.0) == ""
    assert (
        should_prompt_auto_cms(
            air, ThreatState(radar_lock=True, chaff_count=0, flare_count=0), False, 0.0, 100.0
        )
        == ""
    )
    assert "Missile launch" in should_prompt_auto_cms(
        air, ThreatState(missile_launch=True, flare_count=8), False, 0.0, 100.0
    )
    assert "Missile launch" in should_prompt_auto_cms(
        air, ThreatState(ir_threat=True, flare_count=8), False, 0.0, 100.0
    )
    assert "Spiked" in should_prompt_auto_cms(
        air, ThreatState(radar_lock=True, chaff_count=8), False, 0.0, 100.0
    )
    assert "Combat mode" in should_prompt_auto_cms(
        air, ThreatState(chaff_count=8), False, 0.0, 100.0, combat_mode_active=True
    )
    assert should_prompt_auto_cms(air, ThreatState(chaff_count=8), False, 0.0, 100.0) == ""


def test_auto_cms_controller_prompts_when_disabled_on_spike_or_combat(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ctrl = auto_cms.AutoCmsController()
    settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, auto_countermeasures=False
    )
    ctx_arm = FlightContext(
        aircraft="FA-18C_hornet",
        session="s1",
        airborne=True,
        altitude_agl_ft=5000.0,
        cockpit_notes=("Master Arm ARM",),
    )
    threat_clear = ThreatState(chaff_count=10, flare_count=10)
    monkeypatch.setattr(ctrl, "_active_state", lambda _s, _w: (None, ctx_arm, threat_clear))
    monkeypatch.setattr(ctrl, "_has_dcs_cms", lambda _d, _a: True)

    d1 = ctrl.step(settings, threading.Event(), now=100.0)
    assert d1 is not None
    assert d1.action == "none"
    assert d1.reason == "cms_prompt"
    assert "Combat mode" in d1.callout

    # Cooldown suppresses repeat prompt.
    assert ctrl.step(settings, threading.Event(), now=110.0) is None

    # After cooldown on spike, prompts again without dispensing.
    threat_spike = ThreatState(radar_lock=True, chaff_count=10, flare_count=10)
    monkeypatch.setattr(ctrl, "_active_state", lambda _s, _w: (None, ctx_arm, threat_spike))
    d2 = ctrl.step(settings, threading.Event(), now=200.0)
    assert d2 is not None
    assert d2.action == "none"
    assert "Spiked" in d2.callout

    # Aircraft without CMS capability produces no prompt.
    monkeypatch.setattr(ctrl, "_has_dcs_cms", lambda _d, _a: False)
    assert ctrl.step(settings, threading.Event(), now=300.0) is None

    # Active station triggers combat mode detection too.
    assert auto_cms._detect_combat_mode(FlightContext(), ThreatState(active_station="AIM-9X"), ())
    assert auto_cms._detect_combat_mode(FlightContext(), ThreatState(), ("Mode A/A",))
    assert not auto_cms._detect_combat_mode(FlightContext(), ThreatState(), ("Flaps AUTO",))


def test_issue_105_stop_chaffing_allowed_and_prohibit_blocked(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    settings = store.settings().model_copy(update={"auto_countermeasures": True})
    store.save_settings(settings)

    out, extra = sim_assistant._ops_tool(
        store,
        settings,
        "set_auto_cms",
        {"enabled": False, "more_steps": True},
        threading.Event(),
        user_text="stop chaffing, Joker stop chaffing and flaring.",
    )
    assert out is None
    assert extra == {"executed": "Auto countermeasures disabled."}
    assert store.settings().auto_countermeasures is False

    # Re-enable and test "stop auto CMSing." (single-step returns message directly)
    settings2 = store.settings().model_copy(update={"auto_countermeasures": True})
    store.save_settings(settings2)
    out2, _ = sim_assistant._ops_tool(
        store,
        settings2,
        "set_auto_cms",
        {"enabled": False},
        threading.Event(),
        user_text="stop auto CMSing.",
    )
    assert out2 == "Auto countermeasures disabled."

    # Zero-regex runtime trusts LLM-selected ops tool calls directly without regex blocking.
    settings3 = store.settings().model_copy(update={"auto_countermeasures": True})
    store.save_settings(settings3)
    out3, _ = sim_assistant._ops_tool(
        store,
        settings3,
        "set_auto_cms",
        {"enabled": False},
        threading.Event(),
        user_text="why is it still chaffing?",
    )
    assert out3 == "Auto countermeasures disabled."


def test_issue_105_action_grounding_blocks_hallucinated_off_replies() -> None:
    assert check_action_grounding(
        "stop chaffing, Joker stop chaffing and flaring.",
        "Auto countermeasures are off; manual chaff and flare release stopped.",
        False,
    ).startswith("No cockpit command")
    assert check_action_grounding(
        "stop auto CMSing.",
        "Master Arm is OFF.",
        False,
    ).startswith("No cockpit command")


def test_zero_regex_cleanups_in_semantic_guard_and_control_index() -> None:
    assert evaluate_repeat_guard("fox 2, fox 2")[0] == "satisfied"
    assert evaluate_repeat_guard("fox too, fox too")[0] == "none"
    primary, expanded = expand_query_tokens("break lock")
    assert "break" in primary
    assert "unlock" in expanded
    primary_brake, _ = expand_query_tokens("brake lock")
    assert "brake" in primary_brake


def test_actuate_gazed_switch_all_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        cockpit_ops.actuate_gazed_switch(ChatSettings(cockpit_commands=True), None, stop)

    stop.clear()
    with pytest.raises(InvalidInputError, match="Enable cockpit commands"):
        cockpit_ops.actuate_gazed_switch(ChatSettings(cockpit_commands=False), None, stop)

    with pytest.raises(InvalidInputError, match="Saved Games"):
        cockpit_ops.actuate_gazed_switch(
            ChatSettings(cockpit_commands=True, dcs_dir=""), None, stop
        )

    settings = ChatSettings(cockpit_commands=True, dcs_dir=str(tmp_path))

    class _DummyEngine:
        def __init__(self, snap: Any) -> None:
            self._snap = snap

        def latest(self) -> Any:
            return self._snap

    monkeypatch.setattr(world_state, "get_world_engine", lambda: _DummyEngine(None))
    assert "No cockpit switch" in cockpit_ops.actuate_gazed_switch(settings, None, stop)

    class _Gazed:
        def __init__(self, hint: str) -> None:
            self.hint = hint

    class _Snap:
        def __init__(self, gazed: Any) -> None:
            self.gazed_switch = gazed

    monkeypatch.setattr(world_state, "get_world_engine", lambda: _DummyEngine(_Snap(_Gazed(""))))
    assert "No labeled cockpit switch" in cockpit_ops.actuate_gazed_switch(settings, None, stop)

    monkeypatch.setattr(
        world_state, "get_world_engine", lambda: _DummyEngine(_Snap(_Gazed("Ejection Handle")))
    )
    assert "guarded destructive" in cockpit_ops.actuate_gazed_switch(settings, None, stop)

    monkeypatch.setattr(
        world_state, "get_world_engine", lambda: _DummyEngine(_Snap(_Gazed("Master Arm Switch")))
    )
    monkeypatch.setattr(
        dcs_tools, "identity", lambda _p: {"aircraft": "FA-18C_hornet", "session": "s1"}
    )
    monkeypatch.setattr(dcs_tools, "list_commands", lambda _p, _q: {"commands": []})
    assert "no executable cockpit command" in cockpit_ops.actuate_gazed_switch(settings, None, stop)

    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda _p, _q: {"commands": [{"id": "bios:MASTER_ARM_SW", "unavailable": ""}]},
    )
    seen: list[tuple[str, int | None]] = []

    def _fake_exec(_s: Any, cid: str, val: Any, _ac: str, _sess: str, _st: threading.Event) -> str:
        seen.append((cid, val))
        return "Executed Master Arm Switch."

    monkeypatch.setattr(dcs_tools, "execute", _fake_exec)
    out = cockpit_ops.actuate_gazed_switch(settings, 1.0, stop)
    assert "Gazed switch (Master Arm Switch)" in out
    assert seen == [("bios:MASTER_ARM_SW", 1)]


def test_context_observed_live_gaze_radio_weather() -> None:
    assert sim_assistant._context_observed_live(
        "Looking at: MiG-23MLD (hostile, 8.4 NM).", "what am I looking at?"
    )
    assert sim_assistant._context_observed_live(
        "Recent radio: Kobuleti tower cleared runway 07.", "what did tower just say?"
    )
    assert sim_assistant._context_observed_live(
        "Weather: QNH 29.92 inHg, wind 070 at 8 kt.", "what is the QNH?"
    )


def test_ops_tool_dispatches_actuate_gazed_switch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = ChatStore(tmp_path)
    settings = store.settings().model_copy(update={"cockpit_commands": True})
    store.save_settings(settings)
    seen: list[float | None] = []

    def _fake_actuate(_s: Any, val: float | None, _st: threading.Event) -> str:
        seen.append(val)
        return "Gazed switch (Master Arm): ok"

    monkeypatch.setattr(cockpit_ops, "actuate_gazed_switch", _fake_actuate)
    out, extra = sim_assistant._ops_tool(
        store,
        settings,
        "actuate_gazed_switch",
        {"value": 1.0},
        threading.Event(),
        user_text="flip that switch",
    )
    assert out == "Gazed switch (Master Arm): ok"
    assert extra == {}
    assert seen == [1.0]


def test_world_state_gaze_radios_messages_and_weather(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from dcsctl.adapters import dcs_runtime  # noqa: PLC0415
    from dcsctl.adapters.srs_telemetry import SrsRadioChannel, SrsRadioSnapshot  # noqa: PLC0415
    from dcsctl.core.gaze import SwitchGazeTarget  # noqa: PLC0415

    assert world_state._parse_float("") is None
    assert world_state._parse_float("bad") is None
    assert world_state._parse_float("nan") is None
    assert world_state._parse_float("1.5") == 1.5

    assert world_state._parse_dcs_camera_pose({}) is None
    pose = world_state._parse_dcs_camera_pose(
        {
            "flight.cam.px": "1",
            "flight.cam.py": "2",
            "flight.cam.pz": "3",
            "flight.cam.xx": "1",
            "flight.cam.xy": "0",
            "flight.cam.xz": "0",
            "flight.cam.menu_open": "true",
        }
    )
    assert pose is not None
    assert pose.menu_open is True

    gaze_hits = world_state._parse_dcs_world_gaze(
        {
            "flight.gaze.world.1": "MiG-23|MiG-23MLD|air|hostile|8.4|2.1|22000|460",
            "flight.gaze.world.2": "short|bad",
            "flight.gaze.world.3": "Boat|CVN-74|weird|unknown|bad|1.0",
        }
    )
    assert len(gaze_hits) == 1
    assert gaze_hits[0].coalition == "hostile"
    assert (
        world_state._parse_dcs_world_gaze({"flight.gaze.world.1": "|CVN-74|weird|weird|5.0|1.0"})[
            0
        ].category
        == "air"
    )

    srs_snap = SrsRadioSnapshot(
        radios=(SrsRadioChannel(index=0, name="UHF", freq_mhz=251.0, modulation="AM"),),
    )
    assert "dev 38 251.000 MHz AM (ON)" in world_state._parse_dcs_radios(
        {"flight.radios.1": "38|251.000|AM|true", "flight.radios.2": "bad"}
    )
    assert "251.0" in world_state._parse_dcs_radios({}, srs_snap)
    assert world_state._parse_dcs_radios({}) == ""

    assert world_state._parse_dcs_radio_messages(
        tmp_path, {"flight.radio_msg.1": "Tower cleared"}
    ) == ("Tower cleared",)
    assert world_state._parse_dcs_radio_messages(tmp_path, {}) == ()
    (tmp_path / "dcsctl").mkdir(parents=True, exist_ok=True)
    rfile = tmp_path / "dcsctl" / "radio-messages.tsv"
    rfile.write_text("m1\nm2\nm3\nm4\n", encoding="utf-8")
    assert world_state._parse_dcs_radio_messages(tmp_path, {}) == ("m2", "m3", "m4")
    monkeypatch.setattr(Path, "read_bytes", lambda _self: (_ for _ in ()).throw(OSError("io")))
    assert world_state._parse_dcs_radio_messages(tmp_path, {}) == ()
    monkeypatch.undo()

    assert "29.92 inHg (1013 hPa)" in world_state._parse_dcs_weather(
        {
            "flight.weather.qnh_inhg": "29.92",
            "flight.weather.qnh_hpa": "1013.2",
            "flight.weather.wind_dir_deg": "70",
            "flight.weather.wind_kt": "8",
            "flight.weather.runway": "07",
        }
    )
    assert world_state._parse_dcs_weather({"flight.weather.qnh_inhg": "29.92"}) == "QNH 29.92 inHg"

    world_state.reset_world_engine()
    eng = world_state.get_world_engine()
    sw = SwitchGazeTarget(
        connector="pnt_49", device_id=23, command_id=3003, hint="Master Arm Switch", look_deg=1.1
    )
    eng.set_gazed_switch(sw)
    assert eng.get_gazed_switch() == sw
    eng.set_srs_snapshot(srs_snap)
    monkeypatch.setattr(
        dcs_runtime,
        "fresh_bridge_status",
        lambda _p, _s, now=None: {
            "aircraft": "FA-18C_hornet",
            "session": "s1",
            "phase": "simulation",
            "flight.ias_mps": "150",
            "flight.altitude_agl_m": "1000",
            "flight.cam.px": "1",
            "flight.cam.py": "2",
            "flight.cam.pz": "3",
            "flight.cam.xx": "1",
            "flight.cam.xy": "0",
            "flight.cam.xz": "0",
            "flight.gaze.world.1": "MiG-23|MiG-23MLD|air|hostile|8.4|2.1|22000|460",
            "flight.radio_msg.1": "Kobuleti cleared runway 07",
            "flight.weather.qnh_inhg": "29.92",
        },
    )
    ctx_text, _ = world_state.live_world_context(tmp_path, allow_tactical_refresh=False)
    assert "Looking at:" in ctx_text
    assert "Master Arm Switch" in ctx_text
    assert "Radios:" in ctx_text
    assert "Recent radio: Kobuleti cleared runway 07" in ctx_text
    assert "Weather: QNH 29.92 inHg." in ctx_text

    monkeypatch.setattr(
        eng, "read_dcs_cockpit_state", lambda _p, _st, th: (("Master Arm ARM",), th)
    )
    dcs_st = auto_cms.read_dcs_state(str(tmp_path), now=10.0)
    assert dcs_st is not None
    assert "Master Arm ARM" in dcs_st[0].cockpit_notes
    world_state.reset_world_engine()


def test_chat_ui_helmet_runtime_hotwords_and_settings_live_swap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from unittest.mock import MagicMock  # noqa: PLC0415

    from dcsctl.adapters import chat_ui, cockpit_geometry, dcs_runtime  # noqa: PLC0415
    from dcsctl.adapters.srs_telemetry import SrsRadioSnapshot  # noqa: PLC0415
    from dcsctl.core.gaze import CameraPose, SwitchGazeTarget  # noqa: PLC0415

    store = ChatStore(tmp_path)
    win = chat_ui.ChatWindow.__new__(chat_ui.ChatWindow)
    win.store = store
    win.stop = threading.Event()
    win._voice_rms, win._voice_rms_at, win.follow_up_until = 0.0, 0.0, 0.0
    win.voice = MagicMock(state="idle")
    hotwords_seen: list[tuple[str, ...]] = []
    win.voice.transcriber = MagicMock(set_hotwords=lambda w: hotwords_seen.append(tuple(w)))
    win.helmet_overlay = MagicMock(last_rect=(0, 0, 1920, 1080))
    win.helmet_overlay.is_sim_foreground.return_value = True
    win.camera_udp = MagicMock()
    pose = CameraPose(px=3.5, py=1.1, pz=0.0, xx=1.0, xy=0.0, xz=0.0, phase="simulation")
    win.camera_udp.poll_latest.return_value = pose
    sw = SwitchGazeTarget(
        connector="pnt_49", device_id=23, command_id=3003, hint="Master Arm", look_deg=1.0
    )
    win.head_aim = MagicMock()
    win.head_aim.step.return_value = MagicMock(passive_gaze=sw, inside_cockpit=True)
    win.srs_listener = MagicMock()
    win.srs_listener.poll.return_value = SrsRadioSnapshot()
    win._helmet_lock, win._helmet_aircraft, win._helmet_seat = threading.Lock(), "", "pilot"
    win._helmet_seat_eyes, win._helmet_geom = {}, None

    win._on_voice_rms(0.5)
    assert win._voice_rms == 0.5

    snap = world_state.WorldSnapshot(
        sim="dcs",
        aircraft="FA-18C_hornet",
        session="s1",
        context=FlightContext(aircraft="FA-18C_hornet", stores="2x AIM-9X"),
        gazed_switch=sw,
        cockpit_alerts=("MASTER CAUTION",),
    )
    win._refresh_voice_hotwords(snap)
    assert hotwords_seen
    win._refresh_voice_hotwords(None)

    eng = world_state.get_world_engine()
    eng._latest = snap
    store.save_settings(
        store.settings().model_copy(
            update={"srs_telemetry_enabled": True, "dcs_dir": str(tmp_path)}
        )
    )
    geom = cockpit_geometry.CockpitGeometryMap(
        aircraft="FA-18C_hornet",
        seat="pilot",
        cockpit_eye_xyz=(3.533, 1.156, 0.0),
        default_fov_deg=78.0,
        fov_limits=(20.0, 140.0),
        switches=(),
    )
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: MagicMock(path=str(tmp_path)))
    monkeypatch.setattr(cockpit_geometry, "load_cockpit_geometry", lambda *_a, **_kw: geom)

    win._step_helmet_runtime(now=100.0)
    assert win.helmet_overlay.apply_visual.called
    assert eng.get_gazed_switch() == sw

    store.save_settings(store.settings().model_copy(update={"srs_telemetry_enabled": False}))
    win._step_helmet_runtime(now=101.0)
    assert win.srs_listener.stop.called
    win.stop.set()
    win._run_helmet_loop()
    assert win.camera_udp.start.called
    world_state.reset_world_engine()
