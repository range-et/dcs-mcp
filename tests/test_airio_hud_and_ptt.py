# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for top-center HUD banner formatting, HOTAS joystick PTT, and tactical_picture."""

from __future__ import annotations

import ctypes
import sys
import types
from pathlib import Path
from typing import Any, cast

import pytest

from dcsctl.adapters import dcs_tools, flight_observation, sim_assistant, tactical
from dcsctl.adapters import voice as voice_adapter
from dcsctl.core.hud_banner import HudTone, compact_hud_text, format_hud_wire, infer_hud_tone
from dcsctl.core.tactical import TacticalAirbase, TacticalContact, TacticalSnapshot
from dcsctl.core.voice import normalize_ptt_key, parse_joy_ptt


def test_hud_banner_formatting_tones_and_wire_validation() -> None:
    assert compact_hud_text("**Lock** sent.\n[Debug] F-14B") == "Lock sent."
    assert compact_hud_text("abc", max_chars=0) == ""
    assert compact_hud_text("abcdef", max_chars=3) == "abc"
    assert compact_hud_text("abcdefghij", max_chars=7) == "abcd..."

    assert infer_hud_tone("Blocked: invalid") == "error"
    assert infer_hud_tone("OpenRouter returned HTTP 401") == "error"
    assert infer_hud_tone("Cancelled.") == "warn"
    assert infer_hud_tone("Radar - STT Lock Enemy Ahead: sent.") == "ok"

    wire = format_hud_wire("100-1", 8, "ok", "JOKER", "STT Lock sent.")
    assert wire == "100-1\n8\nok\nJOKER\nSTT Lock sent."
    with pytest.raises(ValueError, match="Invalid HUD banner ID"):
        format_hud_wire("bad id", 8, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match="TTL"):
        format_hud_wire("1-1", True, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match="TTL"):
        format_hud_wire("1-1", 31, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match="Unsupported HUD tone"):
        format_hud_wire("1-1", 5, cast(HudTone, "loud"), "JOKER", "x")


def test_hotas_joystick_ptt_parsing_winmm_polling_and_edge_tracker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert parse_joy_ptt("Joy0:Btn24") == (0, 24)
    assert parse_joy_ptt("Joy15:Btn32") == (15, 32)
    assert parse_joy_ptt("F8") is None
    assert parse_joy_ptt("Joy16:Btn1") is None
    assert normalize_ptt_key("Joy0:Btn24") == "Joy0:Btn24"

    poller = voice_adapter.WindowsKeyPoller()
    monkeypatch.setattr(sys, "platform", "linux")
    assert poller.is_joy_button_pressed(0, 24) is False

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", None, raising=False)
    assert poller.is_joy_button_pressed(0, 24) is False

    def fake_joy_get_pos_ex(slot: int, ptr: Any) -> int:
        if slot == 1:
            return 1
        arr = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32 * 13)).contents
        arr[8] = 1 << 23  # Button 24 held
        return 0

    fake_winmm = types.SimpleNamespace(joyGetPosEx=fake_joy_get_pos_ex)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(winmm=fake_winmm), raising=False)
    assert poller.is_joy_button_pressed(-1, 24) is False
    assert poller.is_joy_button_pressed(0, 0) is False
    assert poller.is_joy_button_pressed(1, 24) is False
    assert poller.is_joy_button_pressed(0, 24) is True
    assert poller.is_joy_button_pressed(0, 25) is False

    class JoyPoller:
        def __init__(self) -> None:
            self.held = False

        def is_pressed(self, _vk: int) -> bool:
            return False

        def is_joy_button_pressed(self, slot: int, btn: int) -> bool:
            return self.held and (slot, btn) == (0, 24)

    jp = JoyPoller()
    tracker = voice_adapter.PttEdgeTracker(jp)
    assert tracker.poll("Joy0:Btn24") == "none"
    jp.held = True
    assert tracker.poll("Joy0:Btn24") == "start"
    jp.held = False
    assert tracker.poll("Joy0:Btn24") == "stop"

    # Poller without joystick method stays safely released.
    class KeyOnly:
        def is_pressed(self, _vk: int) -> bool:
            return False

    assert voice_adapter.PttEdgeTracker(KeyOnly()).poll("Joy0:Btn24") == "none"


def test_tactical_brief_and_sim_assistant_tactical_picture_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="picture or divert"):
        dcs_tools.tactical_brief(tmp_path, "invalid")

    snap = TacticalSnapshot(
        session="s-1",
        model_time_s=42.0,
        own_coalition=2,
        contacts=(
            TacticalContact(
                name="Bandit-1",
                type_name="MiG-29A",
                coalition=1,
                x=18520.0,
                y=3048.0,
                z=0.0,
            ),
        ),
        airbases=(TacticalAirbase(name="Kutaisi", coalition=2, x=9260.0, y=50.0, z=0.0),),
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
                "engine.fuel_internal": 2000.0,
            }
        },
    )

    pic = sim_assistant.call(tmp_path, "tactical_picture", {"mode": "picture"})
    assert pic["mode"] == "picture"
    assert pic["contacts"] == 1
    assert "MiG-29A" in pic["summary"]

    div = sim_assistant.call(tmp_path, "tactical_picture", {"mode": "divert"})
    assert div["mode"] == "divert"
    assert "Kutaisi" in div["summary"]

    empty_snap = snap.model_copy(update={"airbases": ()})
    monkeypatch.setattr(tactical, "fetch_tactical_snapshot", lambda _p: empty_snap)
    no_div = dcs_tools.tactical_brief(tmp_path, "divert")
    assert no_div["divert"] is None
    assert "No friendly airbases" in no_div["summary"]

    with pytest.raises(ValueError, match="picture or divert"):
        sim_assistant.call(tmp_path, "tactical_picture", {"mode": "bad"})

    assert sim_assistant._is_live_observation("read_telemetry", {"observed": "not-a-dict"}) is False
