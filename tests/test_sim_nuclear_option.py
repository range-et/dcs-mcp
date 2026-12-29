# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the optional Nuclear Option simulator plugin and Auto-CMS planner."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import dcs_paths, mcp_server
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.assists import CmsActionKind, ThreatState, decide_auto_cms
from dcsctl.core.errors import DcsctlError, IoError
from dcsctl.sims import SimPlugin, _win32_input
from dcsctl.sims import nuclear_option as no_mod
from dcsctl.sims.nuclear_option import (
    DEFAULT_BINDINGS,
    NuclearOptionBinding,
    NuclearOptionPlugin,
    default_telemetry_path,
    load_bindings,
    parse_rewired_xml,
    parse_telemetry_json,
    plan_nuclear_option_cms,
    read_telemetry_file,
)


def test_default_bindings_match_verified_rewired_actions() -> None:
    by_name = {b.name: b for b in DEFAULT_BINDINGS}
    expected = {
        "Countermeasures": ("X", (), False),
        "Next Countermeasure": ("V", (), False),
        "Fire": ("Space", (), False),
        "Next Weapon": ("Tab", (), False),
        "Previous Weapon": ("[", (), False),
        "Gear": ("G", (), False),
        "Brake": ("B", (), False),
        "Flight Assist": ("F", (), False),
        "Night Vis": ("N", (), False),
        "Radar": ("R", (), False),
        "Toggle Engine": ("I", (), True),
        "Nav Lights": ("O", (), False),
        "Link Guns": ("U", (), False),
        "Turret Control": ("H", (), False),
        "Radial Menu": ("J", (), False),
        "Weapon Wheel": ("K", (), False),
        "Select": ("Enter", (), False),
        "Cancel": ("Backspace", (), False),
        "Eject": ("E", ("Ctrl", "Shift"), True),
    }
    assert set(by_name) == set(expected)
    for name, (key, modifiers, destructive) in expected.items():
        binding = by_name[name]
        assert binding.key == key
        assert binding.modifiers == modifiers
        assert binding.destructive is destructive
    assert by_name["Eject"].combo() == "Ctrl+Shift+E"
    assert by_name["Countermeasures"].combo() == "X"


def test_default_telemetry_path_uses_localappdata_or_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert default_telemetry_path() == tmp_path / "dcsctl" / "nuclear_option" / "telemetry.json"
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    fallback = default_telemetry_path()
    assert fallback.parts[-4:] == ("Local", "dcsctl", "nuclear_option", "telemetry.json")


def test_parse_rewired_xml_extracts_namespaced_and_custom_bindings() -> None:
    xml_text = (
        '\ufeff<?xml version="1.0" encoding="utf-16"?>'
        '<KeyboardMap dataVersion="2" xmlns="http://guavaman.com/rewired">'
        "<buttonMaps>"
        "<ActionElementMap>"
        "<actionId>12</actionId><keyboardKeyCode>99</keyboardKeyCode>"
        "<modifierKey1>0</modifierKey1><modifierKey2>0</modifierKey2><modifierKey3>0</modifierKey3>"
        "<enabled>true</enabled>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>12</actionId><keyboardKeyCode>122</keyboardKeyCode>"
        "<enabled>true</enabled>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>16</actionId><keyboardKeyCode>101</keyboardKeyCode>"
        "<modifierKey1>1</modifierKey1><modifierKey2>3</modifierKey2>"
        "<modifierKey3>1</modifierKey3><enabled>true</enabled>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>10</actionId><keyboardKeyCode>118</keyboardKeyCode>"
        "<enabled>false</enabled>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>999</actionId><keyboardKeyCode>100</keyboardKeyCode>"
        "<enabled>true</enabled>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>not-an-int</actionId><keyboardKeyCode>100</keyboardKeyCode>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>11</actionId><keyboardKeyCode>0</keyboardKeyCode>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>14</actionId><keyboardKeyCode></keyboardKeyCode>"
        "</ActionElementMap>"
        "<ActionElementMap>"
        "<actionId>15</actionId><keyboardKeyCode>282</keyboardKeyCode>"
        "<modifierKey1>2</modifierKey1><modifierKey2>99</modifierKey2>"
        "</ActionElementMap>"
        "</buttonMaps>"
        "</KeyboardMap>"
    )
    parsed = parse_rewired_xml(xml_text)
    assert set(parsed) == {"Countermeasures", "Eject", "Radar"}
    assert parsed["Countermeasures"].key == "C"
    assert parsed["Countermeasures"].modifiers == ()
    assert parsed["Eject"].combo() == "Ctrl+Shift+E"
    assert parsed["Eject"].destructive is True
    assert parsed["Radar"].combo() == "Alt+F1"


@pytest.mark.parametrize(
    "bad_xml",
    [
        "",
        "   ",
        "<!DOCTYPE foo [<!ENTITY xxe 'boom'>]><KeyboardMap/>",
        "<!ENTITY evil 'x'><KeyboardMap/>",
        "<KeyboardMap><unclosed>",
    ],
)
def test_parse_rewired_xml_rejects_empty_unsafe_and_malformed(bad_xml: str) -> None:
    assert parse_rewired_xml(bad_xml) == {}


def test_load_bindings_merges_overrides_and_falls_back_to_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    override_xml = (
        "<KeyboardMap><buttonMaps>"
        "<ActionElementMap>"
        "<actionId>12</actionId><keyboardKeyCode>122</keyboardKeyCode><enabled>true</enabled>"
        "</ActionElementMap>"
        "</buttonMaps></KeyboardMap>"
    )
    merged = load_bindings(xml_sources=[override_xml])
    assert merged["Countermeasures"].key == "Z"
    assert merged["Next Countermeasure"].key == "V"

    monkeypatch.setattr(no_mod, "_read_registry_keyboard_xmls", lambda: ())
    defaults = load_bindings()
    assert defaults["Countermeasures"].key == "X"

    # #42: Explicitly disabled or unbound XML actions remove stale default bindings.
    disabled_xml = (
        "<KeyboardMap><buttonMaps>"
        "<ActionElementMap><actionId>10</actionId><keyboardKeyCode>118</keyboardKeyCode>"
        "<enabled>false</enabled></ActionElementMap>"
        "<ActionElementMap><actionId>bad</actionId><keyboardKeyCode>0</keyboardKeyCode>"
        "</ActionElementMap>"
        "</buttonMaps></KeyboardMap>"
    )
    pruned = load_bindings(xml_sources=[disabled_xml, "<bad xml"])
    assert "Next Countermeasure" not in pruned
    assert pruned["Countermeasures"].key == "X"
    assert len(defaults) == len(DEFAULT_BINDINGS)


def test_parse_telemetry_json_maps_flight_and_seekers() -> None:
    ctx, thr = parse_telemetry_json(
        {
            "aircraft": " FS-12 Revoker ",
            "session": "free-flight-1",
            "airborne": True,
            "paused": False,
            "multiplayer": False,
            "ias_kt": 410,
            "altitude_agl_ft": 3200.5,
            "heading_deg": -10.0,
            "gear_down": False,
            "gun_rounds": 450.0,
            "missiles": 6,
            "stores": "4x IRM-S2, 2x Scythe",
            "incoming_seekers": ["ir", "ARH", "", 42],
            "active_cm": "Flare Ejector",
            "flare_count": 24,
            "chaff_count": 12,
            "threat_bearing_deg": 375.0,
            "emitters": 2,
        }
    )
    assert ctx.sim == "nuclear_option"
    assert ctx.aircraft == "FS-12 Revoker"
    assert ctx.session == "free-flight-1"
    assert ctx.airborne is True
    assert ctx.paused is False
    assert ctx.multiplayer is False
    assert ctx.ias_kt == 410.0
    assert ctx.altitude_agl_ft == 3200.5
    assert ctx.heading_deg == 350.0
    assert ctx.gear_down is False
    assert ctx.gun_rounds == 450
    assert ctx.missiles == 6
    assert ctx.stores == "4x IRM-S2, 2x Scythe"
    assert ctx.flare == 24
    assert ctx.chaff == 12
    assert thr.ir_threat is True
    assert thr.missile_launch is True
    assert thr.radar_lock is True
    assert thr.bearing_deg == 15.0
    assert thr.bearing_frame == "compass"
    assert thr.emitters == 2
    assert thr.active_station == "flares"
    assert thr.flare_count == 24
    assert thr.chaff_count == 12


def test_parse_telemetry_json_handles_seeker_variants_and_dirty_values() -> None:
    # Laser/Optical seeker triggers missile_launch without ir_threat or radar_lock.
    ctx_opt, thr_opt = parse_telemetry_json(
        {
            "altitude_agl_ft": 120.0,
            "incoming_seekers": ["Laser", "Optical"],
            "active_cm": "Radar Jammer",
            "emitters": -3,
            "ias_kt": float("nan"),
            "gun_rounds": True,
            "missiles": float("inf"),
            "aircraft": 123,
            "heading_deg": True,
        }
    )
    assert ctx_opt.airborne is True
    assert ctx_opt.paused is True
    assert ctx_opt.multiplayer is True
    assert ctx_opt.aircraft == ""
    assert ctx_opt.ias_kt is None
    assert ctx_opt.gun_rounds is None
    assert ctx_opt.missiles is None
    assert ctx_opt.heading_deg is None
    assert thr_opt.missile_launch is True
    assert thr_opt.ir_threat is False
    assert thr_opt.radar_lock is False
    assert thr_opt.active_station == "jammer"
    assert thr_opt.emitters == 0

    # SARH / ARAD / radar_warning set radar_lock; non-list seekers handled cleanly.
    _, thr_sarh = parse_telemetry_json({"incoming_seekers": ["SARH"], "active_cm": "Chaff Pod"})
    assert thr_sarh.radar_lock is True
    assert thr_sarh.missile_launch is True
    assert thr_sarh.ir_threat is False
    assert thr_sarh.active_station == "chaff"

    _, thr_arad = parse_telemetry_json({"incoming_seekers": ["ARAD"], "active_cm": "other"})
    assert thr_arad.radar_lock is True
    assert thr_arad.active_station == "other"

    # Passive radar_warning search emitters do NOT set radar_lock; explicit radar_lock does.
    ctx_passive, thr_passive = parse_telemetry_json(
        {"incoming_seekers": "not-a-list", "radar_warning": True, "emitters": 3, "active_cm": ""}
    )
    assert ctx_passive.airborne is False
    assert thr_passive.radar_lock is False
    assert thr_passive.missile_launch is False
    assert thr_passive.emitters == 3
    assert thr_passive.active_station == ""

    _, thr_lock = parse_telemetry_json({"radar_lock": True})
    assert thr_lock.radar_lock is True
    assert thr_lock.bearing_frame == "compass"


def test_read_telemetry_file_fresh_stale_missing_and_invalid(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    assert read_telemetry_file(missing) is None

    # Directory stat succeeds while read_text raises OSError.
    assert read_telemetry_file(tmp_path, now=tmp_path.stat().st_mtime) is None

    tel_path = tmp_path / "telemetry.json"
    tel_path.write_text("{bad json", encoding="utf-8")
    assert read_telemetry_file(tel_path, now=tel_path.stat().st_mtime) is None

    tel_path.write_text("[1, 2, 3]", encoding="utf-8")
    assert read_telemetry_file(tel_path, now=tel_path.stat().st_mtime) is None

    payload = {
        "timestamp": 1000.0,
        "aircraft": "CI-22 Cricket",
        "airborne": True,
        "incoming_seekers": ["IR"],
        "active_cm": "flares",
        "flare_count": 16,
    }
    tel_path.write_text(json.dumps(payload), encoding="utf-8")
    os.utime(tel_path, (1000.0, 1000.0))

    fresh = read_telemetry_file(tel_path, now=1001.5, max_age_s=3.0)
    assert fresh is not None
    assert fresh[0].aircraft == "CI-22 Cricket"
    assert fresh[1].ir_threat is True

    # Stale by file mtime.
    assert read_telemetry_file(tel_path, now=1010.0, max_age_s=3.0) is None

    # Fresh mtime, but embedded JSON timestamp is stale.
    os.utime(tel_path, (2000.0, 2000.0))
    assert read_telemetry_file(tel_path, now=2000.5, max_age_s=3.0) is None

    # Uses wall clock when now=None and no embedded timestamp.
    tel_path.write_text(json.dumps({"aircraft": "T/A-30 Compass"}), encoding="utf-8")
    wall_state = read_telemetry_file(tel_path, max_age_s=60.0)
    assert wall_state is not None
    assert wall_state[0].aircraft == "T/A-30 Compass"


@pytest.mark.parametrize(
    ("action", "threat", "expected"),
    [
        ("none", ThreatState(active_station="flares", ir_threat=True, chaff_count=10), ()),
        (
            "flare",
            ThreatState(active_station="flares", ir_threat=True, chaff_count=10),
            ("Countermeasures",),
        ),
        (
            "flare",
            ThreatState(active_station="jammer", ir_threat=True, chaff_count=10),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "flare",
            ThreatState(active_station="chaff", ir_threat=True, chaff_count=10),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "flare",
            ThreatState(active_station="", ir_threat=True, chaff_count=10),
            ("Countermeasures",),
        ),
        (
            "chaff",
            ThreatState(active_station="jammer", radar_lock=True),
            ("Countermeasures",),
        ),
        (
            "chaff",
            ThreatState(active_station="chaff", radar_lock=True, chaff_count=8),
            ("Countermeasures",),
        ),
        (
            "chaff",
            ThreatState(active_station="flares", radar_lock=True),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "chaff",
            ThreatState(active_station="flares", radar_lock=True, chaff_count=8),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "chaff",
            ThreatState(active_station="flares", radar_lock=True, chaff_count=0),
            (),
        ),
        (
            "chaff",
            ThreatState(active_station="", radar_lock=True),
            ("Countermeasures",),
        ),
        (
            "both",
            ThreatState(active_station="jammer", ir_threat=True, radar_lock=True),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "both",
            ThreatState(active_station="jammer", ir_threat=False, radar_lock=True),
            ("Countermeasures",),
        ),
        (
            "both",
            ThreatState(active_station="flares", ir_threat=True, radar_lock=True),
            ("Countermeasures",),
        ),
        (
            "both",
            ThreatState(active_station="flares", ir_threat=False, radar_lock=True),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "both",
            ThreatState(active_station="flares", ir_threat=False, radar_lock=True, chaff_count=6),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "both",
            ThreatState(active_station="flares", ir_threat=False, radar_lock=True, chaff_count=0),
            ("Next Countermeasure", "Countermeasures"),
        ),
        (
            "both",
            ThreatState(active_station="flares", ir_threat=False, radar_lock=False),
            ("Countermeasures",),
        ),
        (
            "both",
            ThreatState(active_station="chaff", ir_threat=True, radar_lock=True, chaff_count=6),
            ("Countermeasures",),
        ),
        (
            "both",
            ThreatState(active_station="", ir_threat=True, radar_lock=True),
            ("Countermeasures",),
        ),
    ],
)
def test_plan_nuclear_option_cms_matrix(
    action: CmsActionKind,
    threat: ThreatState,
    expected: tuple[str, ...],
) -> None:
    assert plan_nuclear_option_cms(action, threat) == expected


def test_plugin_install_running_and_lazy_binding_loading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    install_dir = tmp_path / "Nuclear Option"
    install_dir.mkdir()
    (install_dir / "NuclearOption.exe").write_bytes(b"")

    tel_path = tmp_path / "telemetry.json"
    tel_path.write_text(
        json.dumps({"aircraft": "FS-20 Vortex", "airborne": True}), encoding="utf-8"
    )

    plugin: SimPlugin = NuclearOptionPlugin(
        telemetry_path=tel_path,
        install_candidates=(tmp_path / "missing", install_dir),
        bindings={b.name: b for b in DEFAULT_BINDINGS},
    )
    assert plugin.sim_id == "nuclear_option"
    assert plugin.display_name == "Nuclear Option"
    assert plugin.detect_install() == install_dir

    absent = NuclearOptionPlugin(
        telemetry_path=tmp_path / "absent.json",
        install_candidates=(tmp_path / "nope",),
        bindings={},
    )
    assert absent.detect_install() is None

    monkeypatch.setattr(no_mod, "_is_process_running", lambda img: img == "NuclearOption.exe")
    assert plugin.is_running() is True

    # Lazy binding loading: __init__ and read_state do NOT load bindings; first control call caches.
    load_calls = 0

    def _fake_load() -> dict[str, NuclearOptionBinding]:
        nonlocal load_calls
        load_calls += 1
        return {b.name: b for b in DEFAULT_BINDINGS}

    monkeypatch.setattr(no_mod, "load_bindings", _fake_load)
    default_plugin = NuclearOptionPlugin()
    assert default_plugin.sim_id == "nuclear_option"
    assert load_calls == 0

    lazy_plugin = NuclearOptionPlugin(telemetry_path=tel_path)
    assert lazy_plugin.read_state() is not None
    assert load_calls == 0
    assert lazy_plugin.list_controls("gear", limit=5)
    assert load_calls == 1
    assert lazy_plugin.list_controls("radar", limit=5)
    assert load_calls == 1


def test_plugin_controls_destructive_guard_and_dispense_cms(tmp_path: Path) -> None:
    sent: list[NuclearOptionBinding] = []
    tel_path = tmp_path / "telemetry.json"
    tel_path.write_text(
        json.dumps(
            {
                "aircraft": "FS-20 Vortex",
                "session": "sp-1",
                "airborne": True,
                "paused": False,
                "multiplayer": False,
                "altitude_agl_ft": 2500.0,
                "incoming_seekers": ["IR"],
                "active_cm": "jammer",
                "flare_count": 20,
            }
        ),
        encoding="utf-8",
    )

    plugin = NuclearOptionPlugin(
        telemetry_path=tel_path,
        bindings={
            **{b.name: b for b in DEFAULT_BINDINGS},
            "Unbound": NuclearOptionBinding(action_id=99, name="Unbound", key=""),
            "Jettison Stores": NuclearOptionBinding(
                action_id=98, name="Jettison Stores", key="Z", destructive=False
            ),
        },
        send_key=sent.append,
    )

    # list_controls supports synonym-expanded queries and marks destructive controls.
    cms_hits = plugin.list_controls("flares", limit=5)
    assert cms_hits[0].label in {"Countermeasures", "Next Countermeasure"}
    blocked_msg = (
        "guarded action blocked (repeat call required, or switch Guard: Eager in Settings)"
    )
    eject_hits = plugin.list_controls("eject", limit=5)
    assert eject_hits[0].label == "Eject"
    assert eject_hits[0].control_id == "nuclear_option:eject"
    assert eject_hits[0].unavailable == blocked_msg
    assert eject_hits[0].bindings == ("Ctrl+Shift+E",)
    assert plugin.list_controls("toggle engine", limit=5)[0].unavailable == blocked_msg
    assert plugin.list_controls("jettison", limit=5)[0].unavailable == blocked_msg
    assert plugin.list_controls("unbound", limit=5)[0].bindings == ()
    assert "Next Countermeasure" in plugin.execute_control("nuclear_option:next_countermeasure")
    sent.clear()

    # execute_control refuses destructive Eject, Toggle Engine, semantic-guard hits, and unknown.
    for req in ("eject", "toggle engine", "jettison stores", "shut off the engine"):
        assert "Refused destructive" in plugin.execute_control(req)
    assert "Unknown Nuclear Option control" in plugin.execute_control("nonexistent control")
    assert sent == []

    # Eager mode (allow_destructive=True) makes destructive controls available and executable.
    assert plugin.list_controls("eject", limit=5, allow_destructive=True)[0].unavailable == ""
    assert "Unknown Nuclear Option control" in plugin.execute_control(
        "shut off the engine", allow_destructive=True
    )
    assert "Eject" in plugin.execute_control("eject", allow_destructive=True)
    assert [b.name for b in sent] == ["Eject"]
    sent.clear()

    # Valid non-destructive control dispatches cleanly.
    assert "Gear" in plugin.execute_control("gear")
    assert [b.name for b in sent] == ["Gear"]

    # End-to-end Auto-CMS: IR launch on jammer cycles V -> X.
    sent.clear()
    state = plugin.read_state()
    assert state is not None
    ctx, threat = state
    decision = decide_auto_cms(ctx, threat, last_dispense_at=0.0, now=10.0, enabled=True)
    assert decision.action == "flare"
    cms_out = plugin.dispense_cms(decision.action, threat)
    assert "Next Countermeasure" in cms_out
    assert "Countermeasures" in cms_out
    assert [b.name for b in sent] == ["Next Countermeasure", "Countermeasures"]

    # End-to-end Auto-CMS: ARH radar launch on flares cycles V -> X to jammer.
    sent.clear()
    arh_ctx, arh_threat = parse_telemetry_json(
        {
            "aircraft": "FS-20 Vortex",
            "airborne": True,
            "paused": False,
            "multiplayer": False,
            "altitude_agl_ft": 4000.0,
            "incoming_seekers": ["ARH"],
            "active_cm": "flares",
            "flare_count": 20,
        }
    )
    arh_decision = decide_auto_cms(arh_ctx, arh_threat, last_dispense_at=0.0, now=10.0)
    assert arh_decision.action == "both"
    plugin.dispense_cms(arh_decision.action, arh_threat)
    assert [b.name for b in sent] == ["Next Countermeasure", "Countermeasures"]

    # Missing required CMS binding raises ValueError before sending any keys.
    empty_plugin = NuclearOptionPlugin(telemetry_path=tel_path, bindings={}, send_key=sent.append)
    sent.clear()
    with pytest.raises(ValueError, match="Missing required Nuclear Option CMS binding"):
        empty_plugin.dispense_cms("flare", threat)
    assert sent == []

    # No-op CMS action sends nothing.
    assert plugin.dispense_cms("none", threat) == "No countermeasures dispensed."
    assert sent == []


def test_send_binding_win32_rejects_unfocused_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(no_mod, "_is_process_running", lambda _name: False)
    offline_plugin = NuclearOptionPlugin(telemetry_path=tmp_path / "missing.json", bindings={})
    with pytest.raises(DcsctlError, match="unavailable"):
        offline_plugin.execute_control("gear")
    with pytest.raises(DcsctlError, match="unavailable"):
        offline_plugin.dispense_cms("flare", ThreatState())
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(no_mod, "_is_foreground_process", lambda _name: False)
    with pytest.raises(DcsctlError, match="not focused"):
        no_mod._send_binding_win32(
            NuclearOptionBinding(action_id=12, name="Countermeasures", key="X")
        )


def test_send_vk_chord_and_nuclear_option_win32_wrappers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        _win32_input, "is_process_running", lambda name: name == "NuclearOption.exe"
    )
    monkeypatch.setattr(
        _win32_input, "is_foreground_process", lambda name: name == "NuclearOption.exe"
    )
    assert no_mod._is_process_running("NuclearOption.exe") is True
    assert no_mod._is_foreground_process("NuclearOption.exe") is True

    with pytest.raises(ValueError, match="Unsupported Win32 key name"):
        no_mod._send_binding_win32(NuclearOptionBinding(action_id=12, name="Bad", key="UnknownKey"))

    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(OSError, match="only supported on Windows"):
        _win32_input.send_vk_chord("NuclearOption.exe", [(0x58, False)])

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", None, raising=False)
    monkeypatch.setattr(_win32_input, "is_foreground_process", lambda _name: True)
    with pytest.raises(OSError, match="WinDLL is only supported on Windows"):
        _win32_input.send_vk_chord("NuclearOption.exe", [(0x58, False)])

    monkeypatch.setattr(_win32_input, "is_foreground_process", lambda _name: False)
    with pytest.raises(IoError, match="not focused"):
        _win32_input.send_vk_chord("NuclearOption.exe", [(0x58, False)])

    sent_inputs: list[tuple[int, int, int]] = []
    fail_vk_flags: set[tuple[int, int]] = set()

    def _fake_send(_n: int, inp_ref: Any, _size: int) -> int:
        ki = inp_ref._obj.union.ki
        sent_inputs.append((ki.w_vk, ki.w_scan, ki.dw_flags))
        if (ki.w_vk, ki.dw_flags) in fail_vk_flags:
            return 0
        return 1

    fake_u32 = types.SimpleNamespace(
        MapVirtualKeyW=lambda vk, _mode: vk + 0x100,
        SendInput=_fake_send,
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda _n, **_k: fake_u32, raising=False)
    sleeps: list[float] = []
    monkeypatch.setattr("dcsctl.sims._win32_input.time.sleep", sleeps.append)
    monkeypatch.setattr(_win32_input, "is_foreground_process", lambda _name: True)

    no_mod._send_binding_win32(
        NuclearOptionBinding(action_id=12, name="Chord", key="Up", modifiers=("Ctrl",))
    )
    assert sent_inputs == [
        (0x11, 0x111, 0),
        (0x26, 0x126, _win32_input._KEYEVENTF_EXTENDEDKEY),
        (0x26, 0x126, _win32_input._KEYEVENTF_KEYUP | _win32_input._KEYEVENTF_EXTENDEDKEY),
        (0x11, 0x111, _win32_input._KEYEVENTF_KEYUP),
    ]
    assert sleeps == [0.03, 0.03]

    # hold_s=0 skips sleeping; mid-chord failure releases keys and suppresses cleanup errors.
    sleeps.clear()
    sent_inputs.clear()
    _win32_input.send_vk_chord("NuclearOption.exe", [(0x58, False)], hold_s=0.0)
    assert sleeps == []
    assert sent_inputs == [(0x58, 0x158, 0), (0x58, 0x158, _win32_input._KEYEVENTF_KEYUP)]

    sent_inputs.clear()
    fail_vk_flags.add((0x26, _win32_input._KEYEVENTF_EXTENDEDKEY))
    fail_vk_flags.add((0x11, _win32_input._KEYEVENTF_KEYUP))
    with pytest.raises(OSError, match="SendInput failed"):
        _win32_input.send_vk_chord("NuclearOption.exe", [(0x11, False), (0x26, True)], hold_s=0.0)
    assert sent_inputs == [
        (0x11, 0x111, 0),
        (0x26, 0x126, _win32_input._KEYEVENTF_EXTENDEDKEY),
        (0x11, 0x111, _win32_input._KEYEVENTF_KEYUP),
    ]

    # Focus lost mid-chord aborts before 2nd keydown and releases 1st key safely.
    fail_vk_flags.clear()
    sent_inputs.clear()
    fg_seq = iter([True, True, False])
    monkeypatch.setattr(_win32_input, "is_foreground_process", lambda _name: next(fg_seq))
    with pytest.raises(IoError, match="lost foreground focus"):
        _win32_input.send_vk_chord("NuclearOption.exe", [(0x11, False), (0x26, True)], hold_s=0.0)
    assert sent_inputs == [
        (0x11, 0x111, 0),
        (0x11, 0x111, _win32_input._KEYEVENTF_KEYUP),
    ]


@pytest.mark.anyio
async def test_local_data_dir_and_mcp_set_auto_cms_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert dcs_paths.local_data_dir() == tmp_path / "dcsctl"
    assert dcs_paths.local_data_dir("models", "kokoro") == tmp_path / "dcsctl" / "models" / "kokoro"
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert dcs_paths.local_data_dir("x").parts[-3:] == ("Local", "dcsctl", "x")

    store = ChatStore(tmp_path / "store")
    server = mcp_server.create_server(store)
    assert store.settings().auto_countermeasures is False

    on_res = await server.call_tool("set_auto_cms", {"enabled": True})
    assert "Auto countermeasures enabled." in str(on_res)
    assert store.settings().auto_countermeasures is True

    off_res = await server.call_tool("set_auto_cms", {"enabled": False})
    assert "Auto countermeasures disabled." in str(off_res)
    assert store.settings().auto_countermeasures is False
