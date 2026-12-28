# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for top-center HUD banner formatting, HOTAS joystick PTT, and tactical_picture."""

from __future__ import annotations

import ctypes
import sys
import types
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl.adapters import dcs_tools, flight_observation, sim_assistant, tactical
from dcsctl.adapters import voice as voice_adapter
from dcsctl.core.aircraft_modules import split_aircraft_query
from dcsctl.core.hud_banner import HudTone, compact_hud_text, format_hud_wire, infer_hud_tone
from dcsctl.core.tactical import (
    TacticalAirbase,
    TacticalContact,
    TacticalSnapshot,
    normalize_fuel_kg,
)
from dcsctl.core.voice import normalize_ptt_key, parse_joy_ptt


def test_hud_banner_formatting_tones_and_wire_validation() -> None:
    assert compact_hud_text("**Lock** sent.\n[Debug] F-14B") == "Lock sent."
    assert compact_hud_text("  [Debug] indented\nHello") == "Hello"
    assert compact_hud_text("a _b_#c*d   e\n\n  f") == "a bcd e f"
    assert compact_hud_text("FA-18C_hornet [CRUISE_NAV]") == "FA-18C_hornet [CRUISE_NAV]"
    assert compact_hud_text("abc", max_chars=0) == ""
    assert compact_hud_text("abc", max_chars=-1) == ""
    assert compact_hud_text("abc", max_chars=1) == "a"
    assert compact_hud_text("a bc", max_chars=2) == "a"
    assert compact_hud_text("abcdef", max_chars=3) == "abc"
    assert compact_hud_text("abcdef", max_chars=4) == "a..."
    assert compact_hud_text("a   bcdefg", max_chars=7) == "a bc..."
    assert compact_hud_text("abc   defgh", max_chars=7) == "abc..."
    assert compact_hud_text("abcdefghij", max_chars=7) == "abcd..."
    assert compact_hud_text("abcd", max_chars=4) == "abcd"

    for err_msg in (
        "Unavailable: offline",
        "Blocked: invalid",
        "Command not confirmed: timeout",
        "OpenRouter returned HTTP 401",
        "Language model unavailable.",
    ):
        assert infer_hud_tone(err_msg) == "error"
    for warn_msg in (
        "Cancelled.",
        "No matching control.",
        "Not configured yet.",
        "Action unavailable now.",
        "Session expired.",
        "Request timed out.",
        "Hook did not accept command.",
        "No speech detected.",
        "Repeat call required: say 'fox 2, fox 2'.",
    ):
        assert infer_hud_tone(warn_msg) == "warn"
    assert infer_hud_tone("Radar - STT Lock Enemy Ahead: sent.") == "ok"
    # ASCII whitespace & case boundary checks (exact parity with Lua 5.1 inferHudTone)
    for ws in ("\t", "\n", "\v", "\f", "\r", " ", "  \t\r\n"):
        assert infer_hud_tone(f"{ws}BLOCKED: invalid") == "error"
    for non_ws in ("\x08", "\x0e", "\x1f", "!", "\u00a0", "\u2003", "\ufeff", "\u212a"):
        assert infer_hud_tone(f"{non_ws}Blocked: invalid") == "ok"
    assert infer_hud_tone("bloc\u212aed: invalid") == "ok"
    assert infer_hud_tone("UNAVAILABLE: offline") == "error"
    assert infer_hud_tone("EXPIRED session") == "warn"

    wire = format_hud_wire("100-1", 8, "ok", "JOKER", "STT Lock sent.")
    assert wire == "100-1\n8\nok\nJOKER\nSTT Lock sent."
    assert (
        compact_hud_text("F-18 Radar: sent and released. Aircraft effect unverified; no retry.")
        == "F-18 Radar: sent."
    )
    assert (
        compact_hud_text(
            "Gear [Keybind: G]: SENT AND RELEASED. "
            "AIRCRAFT EFFECT UNVERIFIED; NO RETRY. [Keybind: Shift+G]"
        )
        == "Gear: sent."
    )
    assert compact_hud_text("Gear [Keybind: G]") == "Gear"
    assert compact_hud_text("x" * 480) == "x" * 480
    assert compact_hud_text("x" * 481) == "x" * 477 + "..."
    assert format_hud_wire("1-0", 0, "listening", "T" * 60, "B" * 520).split("\n") == [
        "1-0",
        "0",
        "listening",
        "T" * 45 + "...",
        "B" * 477 + "...",
    ]
    assert (
        format_hud_wire("1-120", 120, "thinking", "JOKER", "Wait")
        == "1-120\n120\nthinking\nJOKER\nWait"
    )
    with pytest.raises(ValueError, match=r"^Invalid HUD banner ID\.$"):
        format_hud_wire("bad id", 8, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match=r"^Invalid HUD banner ID\.$"):
        format_hud_wire("1" * 65, 8, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match=r"^HUD banner TTL must be 0\.\.120 seconds\.$"):
        format_hud_wire("1-1", True, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match=r"^HUD banner TTL must be 0\.\.120 seconds\.$"):
        format_hud_wire("1-1", -1, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match=r"^HUD banner TTL must be 0\.\.120 seconds\.$"):
        format_hud_wire("1-1", 121, "ok", "JOKER", "x")
    with pytest.raises(ValueError, match=r"^Unsupported HUD tone\.$"):
        format_hud_wire("1-1", 5, cast(HudTone, "loud"), "JOKER", "x")


@given(
    prefix=st.sampled_from(
        [
            "unavailable:",
            "blocked:",
            "command not confirmed:",
            "openrouter",
            "language model unavailable",
        ]
    ),
    pad=st.text(alphabet=" \t\n", max_size=4),
    rest=st.text(max_size=80),
)
def test_infer_hud_tone_error_prefix_property(prefix: str, pad: str, rest: str) -> None:
    assert infer_hud_tone(f"{pad}{prefix.upper()}{rest}") == "error"


@given(
    term=st.sampled_from(
        [
            "cancelled",
            "no matching",
            "not configured",
            "unavailable",
            "expired",
            "timed out",
            "did not accept",
            "no speech",
        ]
    ),
    before=st.text(alphabet="abcdefghij ", max_size=20),
    after=st.text(max_size=40),
)
def test_infer_hud_tone_warn_term_property(term: str, before: str, after: str) -> None:
    msg = f"Note {before} {term} {after}"
    assert infer_hud_tone(msg) == "warn"


@given(text=st.text(max_size=200))
def test_infer_hud_tone_domain_property(text: str) -> None:
    assert infer_hud_tone(text) in {"ok", "warn", "error"}


@given(text=st.text(max_size=300), max_chars=st.integers(min_value=-5, max_value=260))
def test_compact_hud_text_properties(text: str, max_chars: int) -> None:
    out = compact_hud_text(text, max_chars=max_chars)
    assert compact_hud_text("[Debug] hidden\n" + text, max_chars=max_chars) == out
    if max_chars <= 0:
        assert out == ""
    else:
        assert len(out) <= max_chars
        assert "\n" not in out
        assert out == out.strip()
        if not out.startswith("[Debug]"):
            assert compact_hud_text(out, max_chars=max_chars) == out


@given(
    banner_id=st.from_regex(r"[0-9-]{1,32}", fullmatch=True),
    ttl=st.integers(min_value=0, max_value=30),
    tone=st.sampled_from(["listening", "thinking", "ok", "warn", "error"]),
    title=st.text(max_size=80),
    body=st.text(max_size=550),
)
def test_format_hud_wire_properties(
    banner_id: str, ttl: int, tone: HudTone, title: str, body: str
) -> None:
    wire = format_hud_wire(banner_id, ttl, tone, title, body)
    parts = wire.split("\n")
    assert len(parts) == 5
    assert parts[0] == banner_id
    assert int(parts[1]) == ttl
    assert parts[2] == tone
    assert len(parts[3]) <= 48
    assert len(parts[4]) <= 480


@given(slot=st.integers(min_value=0, max_value=15), btn=st.integers(min_value=1, max_value=32))
def test_parse_joy_ptt_round_trip(slot: int, btn: int) -> None:
    binding = f"Joy{slot}:Btn{btn}"
    assert parse_joy_ptt(binding) == (slot, btn)
    assert normalize_ptt_key(binding) == binding


@given(
    slot=st.integers(min_value=-10, max_value=40),
    btn=st.integers(min_value=-10, max_value=64),
)
def test_parse_joy_ptt_bounds(slot: int, btn: int) -> None:
    valid = 0 <= slot <= 15 and 1 <= btn <= 32
    got = parse_joy_ptt(f"Joy{slot}:Btn{btn}")
    assert (got == (slot, btn)) if valid else (got is None)


@given(val=st.floats(min_value=0.0, max_value=20000.0, allow_nan=False, allow_infinity=False))
def test_normalize_fuel_kg_properties(val: float) -> None:
    assert normalize_fuel_kg(val, "F-15C") == val
    assert normalize_fuel_kg(val, "F-16C_50") is None


@given(
    prefix=st.sampled_from(["f16", "viper", "F-14B", "skyhawk", "raptor", "F-5E", "A-10"]),
    rest=st.text(alphabet=st.characters(whitelist_categories=("L", "N", "Zs")), max_size=40),
)
def test_split_aircraft_query_properties(prefix: str, rest: str) -> None:
    ac, query = split_aircraft_query(f"  {prefix} {rest}  ")
    assert ac == prefix
    assert query == rest.strip()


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
