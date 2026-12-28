# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the optional Falcon BMS 4.38 simulator plugin."""

from __future__ import annotations

import ctypes
import importlib
import math
import sys
import types
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import dcs_runtime, sim_registry
from dcsctl.core.assists import FlightContext, ThreatState, decide_auto_cms
from dcsctl.core.errors import DcsctlError, IoError
from dcsctl.sims import SIM_INSTALL_SPECS, SimPlugin, _win32_input
from dcsctl.sims import bms as bms_mod
from dcsctl.sims.bms import (
    HSIBIT_FLYING,
    LIGHTBIT2_LAUNCH,
    LIGHTBIT3_ONGROUND,
    LIGHTBIT3_SPEEDBRAKE,
    LIGHTBIT_ONGROUND,
    MISCBIT_RALT_VALID,
    SCANCODE_LALT,
    SCANCODE_LCTRL,
    SHM_FLIGHT_DATA,
    SHM_FLIGHT_DATA2,
    SHM_INTELLIVIBE,
    BmsFlightData,
    BmsFlightData2,
    BmsIntellivibeData,
    BmsKeyBinding,
    BmsSimPlugin,
    _dispatch_key_events,
    format_combo_label,
    format_send_input_events,
    is_bms_foreground_win32,
    load_keybindings,
    parse_keyfile_text,
    parse_shared_memory_bytes,
    send_key_events,
)

_SAMPLE_FULL_KEY = """
# Comment line
SimDoNothing -1 0 0XFFFFFFFF 0 0 0 -1 "BMS - Full"
SimToggleMasterFuel 316 0 0x10 3 0 0 1 "FUEL: MASTER Switch - Toggle"
SimFuelDump -1 0 0x20 4 0 0 1 "CKPIT: Dump Fuel"
SimThrottleIdleDetentLeftToggle 314 0 0x17 4 0 0 1 "TQS: Left Throttle - Toggle IDLE/OFF"
SimSlapSwitch 314 0 0x1F 0 0 0 1 "LEFT WALL: SLAP Switch (ECM-PGRM # 5)"
SimEject 117 0 0x12 2 0 0 1 "SEAT: EJECT Handle - Hold For Eject"
SimEjectNoDelay -1 0 0XFFFFFFFF 0 0 0 1 "SEAT: EJECT Handle - No Delay"
SimSelectSRMOverride -1 0 0x20 0 0 0 1 "TQS: DOGFIGHT Switch - DF Override"
AFBrakesToggle -1 0 0x30 0 0 0 1 "TQS: SPD BRAKE Switch - Toggle"
SimCMSUp -1 0 0xC7 4 0 0 1 "STICK: CMS Up"
SimCMSUp -1 0 0xC7 1 0 0 1 "STICK: CMS Up Duplicate Ignored"
SimDropChaff -1 0 0x33 2 0 0 1 "CKPIT: Drop Chaff (non EWS AC)"
SimDropFlare -1 0 0x34 2 0 0 1 "CKPIT: Drop Flare (non EWS AC)"
OTWToggleFrameRate -1 0 0x21 0 0x2E 4 1 "SIM: Display Frame Rate - Toggle"
RadioMessageSend -1 0 0x10 0 0XFFFFFFFF 0 -2 "Radio-send message AWACS"
SimUnboundZero -1 0 0x0 0 0 0 1 "Unbound zero"
SimZeroCategory -1 0 0x22 0 0 0 1 "Landing Gear Toggle"
SimCustomMulti -1 0 0x3B 7 0 0 1 "TEST: Multi Modifier"
SimUnknownDik -1 0 0xEE 1 0 0 1 "TEST: Unknown DIK"
AFGearDown 0 -1 -2 0 0x0 0
SimPOV -1 -1 -3 0 0x0 0
MalformedLineWithoutEnoughTokens
"""


def _make_bms_dir(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "Falcon BMS 4.38"
    cfg = root / "User" / "Config"
    cfg.mkdir(parents=True)
    for name, content in files.items():
        (cfg / name).write_text(content, encoding="utf-8")
    return root


def _field_offset(struct_cls: type[ctypes.Structure], field_name: str) -> int:
    return int(getattr(struct_cls, field_name).offset)


def _set_ded_line(fd: BmsFlightData, row: int, raw: bytes) -> None:
    ctypes.memmove(fd.DEDLines[row], raw, len(raw))


def test_ctypes_struct_layouts_match_bms_headers() -> None:
    assert ctypes.sizeof(BmsFlightData) == 1920
    assert _field_offset(BmsFlightData, "DEDLines") == 236
    assert _field_offset(BmsFlightData, "UFCTChan") == 756
    assert _field_offset(BmsFlightData, "RwrObjectCount") == 764
    assert _field_offset(BmsFlightData, "VersionNum") == 1900

    assert ctypes.sizeof(BmsFlightData2) == 1120
    assert _field_offset(BmsFlightData2, "navMode") == 16
    assert _field_offset(BmsFlightData2, "AAUZ") == 20
    assert _field_offset(BmsFlightData2, "cmdsMode") == 44
    assert _field_offset(BmsFlightData2, "currentTime") == 68
    assert _field_offset(BmsFlightData2, "vehicleACD") == 72
    assert _field_offset(BmsFlightData2, "VersionNum") == 76
    assert _field_offset(BmsFlightData2, "pilotsOnline") == 608
    assert _field_offset(BmsFlightData2, "miscBits") == 1112
    assert _field_offset(BmsFlightData2, "RALT") == 1116

    assert ctypes.sizeof(BmsIntellivibeData) == 52
    assert _field_offset(BmsIntellivibeData, "CollisionCounter") == 8
    assert _field_offset(BmsIntellivibeData, "In3D") == 15
    assert _field_offset(BmsIntellivibeData, "IsExitGame") == 20
    assert _field_offset(BmsIntellivibeData, "Gforce") == 24


def _build_airborne_launch_buffers() -> tuple[bytes, bytes, bytes]:
    fd = BmsFlightData(
        x=1000.0,
        y=2000.0,
        z=-12500.0,
        kias=420.0,
        internalFuel=5200.0,
        externalFuel=1800.0,
        total=7000.0,
        gearPos=0.0,
        speedBrake=0.4,
        currentHeading=275.5,
        hsiBits=HSIBIT_FLYING,
        ChaffCount=48.0,
        FlareCount=24.0,
        RwrObjectCount=4,
    )
    _set_ded_line(fd, 0, b"\x02CNI\x02  UHF 13  \x01\x03\x07\x00")
    _set_ded_line(fd, 1, b"   \x00ignored")
    _set_ded_line(fd, 2, b"STPT 1  HDG 275\x03\x00")
    fd.RWRsymbol[0], fd.bearing[0], fd.lethality[0] = 6, math.radians(10.0), 0.2
    fd.RWRsymbol[1], fd.bearing[1], fd.missileActivity[1], fd.lethality[1] = (
        10,
        math.radians(180.0),
        1,
        0.7,
    )
    fd.RWRsymbol[2] = 11
    fd.bearing[2] = math.radians(-90.0)
    fd.missileActivity[2] = 1
    fd.missileLaunch[2] = 1
    fd.selected[2] = 1
    fd.lethality[2] = float("nan")
    fd.bearing[3] = float("nan")
    fd2 = BmsFlightData2(
        AAUZ=-15000.0,
        cmdsMode=3,
        VersionNum=24,
        pilotsOnline=0,
        miscBits=MISCBIT_RALT_VALID,
        RALT=-13200.0,
    )
    iv = BmsIntellivibeData(In3D=True, IsPaused=False, IsOnGround=False)
    return bytes(fd), bytes(fd2), bytes(iv)


def test_parse_shared_memory_airborne_launch_ded_and_auto_cms() -> None:
    fd_bytes, fd2_bytes, iv_bytes = _build_airborne_launch_buffers()
    ctx, threat = parse_shared_memory_bytes(fd_bytes, fd2_bytes, iv_bytes)
    assert ctx.sim == "bms"
    assert ctx.aircraft == "F-16C_50"
    assert ctx.session == "bms-3d"
    assert ctx.airborne is True
    assert ctx.paused is False
    assert ctx.multiplayer is False
    assert ctx.ias_kt == pytest.approx(420.0)
    assert ctx.altitude_agl_ft == pytest.approx(13200.0)
    assert ctx.heading_deg == pytest.approx(275.5)
    assert ctx.gear_down is False
    assert ctx.speedbrake_out is True
    assert ctx.chaff == 48
    assert ctx.flare == 24
    assert "*CNI* UHF 13 ^deg" in ctx.cockpit_notes
    assert "STPT 1 HDG 275deg" in ctx.cockpit_notes
    assert "CMDS SEMI" in ctx.cockpit_notes
    assert "HSI ILS/TCN" in ctx.cockpit_notes

    assert threat.missile_launch is True
    assert threat.radar_lock is True
    assert threat.bearing_frame == "compass"
    assert threat.emitters == 4
    assert threat.bearing_deg == pytest.approx(270.0)
    assert threat.chaff_count == 48
    assert threat.flare_count == 24

    decision = decide_auto_cms(ctx, threat, last_dispense_at=0.0, now=10.0)
    assert decision.action == "both"
    assert "12 o'clock" in decision.callout
    assert "break right" in decision.callout


def test_parse_shared_memory_fallbacks_and_rwr_priority() -> None:
    with pytest.raises(ValueError, match="buffer too small"):
        parse_shared_memory_bytes(b"\x00" * 10)

    fd = BmsFlightData(
        z=-4000.0,
        kias=300.0,
        currentHeading=0.0,
        yaw=math.pi / 2.0,
        gearPos=1.0,
        lightBits2=LIGHTBIT2_LAUNCH,
        lightBits3=LIGHTBIT3_SPEEDBRAKE,
        ChaffCount=-1.0,
        FlareCount=float("nan"),
        RwrObjectCount=50,
    )
    fd.bearing[0], fd.missileActivity[0], fd.lethality[0] = math.radians(45.0), 1, 0.9
    fd.bearing[1], fd.missileActivity[1], fd.lethality[1] = math.radians(90.0), 0, 0.1
    # Valid RALT reports AGL even with gear down; pilotsOnline > 0 flags multiplayer
    fd2 = BmsFlightData2(
        AAUZ=-8000.0,
        cmdsMode=99,
        pilotsOnline=2,
        miscBits=MISCBIT_RALT_VALID,
        RALT=-4000.0,
    )

    ctx, threat = parse_shared_memory_bytes(bytes(fd), bytes(fd2), b"short")
    assert ctx.airborne is True
    assert ctx.multiplayer is True
    assert ctx.altitude_agl_ft == pytest.approx(4000.0)
    assert ctx.heading_deg == pytest.approx(90.0)
    assert ctx.gear_down is True
    assert ctx.speedbrake_out is True
    assert ctx.chaff is None
    assert ctx.flare is None
    assert "RWR MISSILE LAUNCH" in ctx.cockpit_notes
    assert "FCR OFF" not in ctx.cockpit_notes
    # Falcon BMS 4.37/4.38 sets pilotsOnline == 1 for single-player (#89)
    fd2_sp1 = BmsFlightData2(
        AAUZ=-8000.0, pilotsOnline=1, miscBits=MISCBIT_RALT_VALID, RALT=-4000.0
    )
    ctx_sp1, _ = parse_shared_memory_bytes(bytes(fd), bytes(fd2_sp1), b"short")
    assert ctx_sp1.multiplayer is False
    assert threat.missile_launch is True
    assert threat.radar_lock is True
    assert threat.emitters == 40
    assert threat.bearing_deg == pytest.approx(45.0)
    # Auto-CMS stays inactive in multiplayer
    assert decide_auto_cms(ctx, threat, 0.0, 10.0).action == "none"

    # When RALT_Valid is clear or RALT is NaN, do NOT report MSL as AGL;
    # missing Intellivibe fails closed to paused=True.
    fd2_no_ralt = BmsFlightData2(AAUZ=-9000.0, pilotsOnline=0, miscBits=0, RALT=-3000.0)
    ctx_no_ralt, _ = parse_shared_memory_bytes(bytes(fd), bytes(fd2_no_ralt), None)
    assert ctx_no_ralt.altitude_agl_ft is None
    assert ctx_no_ralt.multiplayer is False
    assert ctx_no_ralt.paused is True

    fd2_nan_ralt = BmsFlightData2(
        AAUZ=-9000.0, pilotsOnline=0, miscBits=MISCBIT_RALT_VALID, RALT=float("nan")
    )
    ctx_nan_ralt, _ = parse_shared_memory_bytes(bytes(fd), bytes(fd2_nan_ralt), None)
    assert ctx_nan_ralt.altitude_agl_ft is None


def test_parse_shared_memory_ground_nan_and_2d_states() -> None:
    fd_ias = BmsFlightData(
        z=-15000.0,
        kias=120.0,
        currentHeading=0.0,
        yaw=0.0,
        gearPos=0.0,
        speedBrake=float("nan"),
        RwrObjectCount=-5,
    )
    # Missing/truncated fd2 fails closed to multiplayer=True and altitude_agl_ft=None
    ctx_ias, threat_none = parse_shared_memory_bytes(bytes(fd_ias), b"short", None)
    assert ctx_ias.airborne is True
    assert ctx_ias.multiplayer is True
    assert ctx_ias.altitude_agl_ft is None
    assert ctx_ias.heading_deg == 0.0
    assert ctx_ias.speedbrake_out is None
    assert threat_none.emitters == 0
    assert threat_none.bearing_deg is None

    fd_nan = BmsFlightData(
        currentHeading=float("nan"),
        yaw=float("nan"),
        gearPos=float("nan"),
        z=-5000.0,
        lightBits=LIGHTBIT_ONGROUND,
    )
    ctx_g1, _ = parse_shared_memory_bytes(bytes(fd_nan))
    assert ctx_g1.airborne is False
    assert ctx_g1.multiplayer is True
    assert ctx_g1.heading_deg is None
    assert ctx_g1.gear_down is None
    assert ctx_g1.session == ""

    fd_nan.lightBits = 0
    fd_nan.lightBits3 = LIGHTBIT3_ONGROUND
    fd_nan.hsiBits = HSIBIT_FLYING
    ctx_g2, _ = parse_shared_memory_bytes(bytes(fd_nan))
    assert ctx_g2.airborne is False
    assert ctx_g2.session == "bms-3d"

    fd_nan.lightBits3 = 0
    iv_2d = BmsIntellivibeData(In3D=False, IsPaused=True)
    ctx_2d, _ = parse_shared_memory_bytes(bytes(fd_nan), None, bytes(iv_2d))
    assert ctx_2d.airborne is False
    assert ctx_2d.paused is True
    assert ctx_2d.session == ""


def test_parse_keyfile_text_and_load_keybindings(tmp_path: Path) -> None:
    parsed = parse_keyfile_text(_SAMPLE_FULL_KEY)
    assert "SimDoNothing" not in parsed
    assert "SimEjectNoDelay" not in parsed
    assert "SimUnboundZero" not in parsed
    assert "AFGearDown" not in parsed
    assert "SimPOV" not in parsed

    assert parsed["SimCMSUp"].combo_label == "Alt+Home"
    assert parsed["SimCMSUp"].description == "STICK: CMS Up"
    assert parsed["SimSelectSRMOverride"].combo_label == "D"
    assert parsed["AFBrakesToggle"].combo_label == "B"
    assert parsed["SimSlapSwitch"].combo_label == "S"
    assert parsed["SimEject"].combo_label == "Ctrl+E"
    assert parsed["OTWToggleFrameRate"].combo_label == "Alt+C, F"
    assert parsed["RadioMessageSend"].combo_dik == 0
    assert parsed["RadioMessageSend"].combo_label == "Q"
    assert parsed["SimCustomMulti"].combo_label == "Ctrl+Alt+Shift+F1"
    assert parsed["SimUnknownDik"].combo_label == "Shift+DIK_0xEE"
    assert format_combo_label(0xC7, 1) == "Shift+Home"

    # Merge priority: Full < Flightdeck < Auto (DX rows in Auto do not erase keyboard bindings)
    bms_root = _make_bms_dir(
        tmp_path,
        {
            "BMS - Full.key": _SAMPLE_FULL_KEY,
            "BMS - Flightdeck.key": 'SimCMSUp -1 0 0xC7 1 0 0 1 "STICK: CMS Up Shift"\n',
            "BMS - Auto.key": (
                'SimSlapSwitch 314 0 0x20 2 0 0 1 "LEFT WALL: SLAP Override"\n'
                "SimCMSUp 23 -1 -2 0 0x0 0\n"
            ),
        },
    )
    merged = load_keybindings(bms_root)
    assert merged["SimCMSUp"].combo_label == "Alt+Home"
    assert merged["SimSlapSwitch"].combo_label == "S"
    assert merged["AFBrakesToggle"].combo_label == "B"

    # Missing keyfiles cleanly yield empty dict
    empty_root = _make_bms_dir(tmp_path / "empty", {})
    assert load_keybindings(empty_root) == {}
    assert load_keybindings(tmp_path / "nonexistent_dir") == {}

    # #43: Active pilot .pop selects its exact .key file without merging BMS - Auto over Full.
    pop_root = _make_bms_dir(
        tmp_path / "pop_case",
        {
            "BMS - Full.key": 'SimSlapSwitch -1 0 0x1F 0 0 0 1 "LEFT WALL: SLAP"\n',
            "BMS - Auto.key": 'SimSlapSwitch 314 0 0x20 2 0 0 1 "LEFT WALL: SLAP Auto"\n',
        },
    )
    (pop_root / "User" / "Config" / "Pilot.pop").write_bytes(b"\x00\x00\x80?BMS - Full\x00\x00")
    pop_loaded = load_keybindings(pop_root)
    assert pop_loaded["SimSlapSwitch"].combo_label == "S"

    # .pop with no matching keyfile (and unreadable .pop) falls back cleanly to standard merge.
    fallback_root = _make_bms_dir(
        tmp_path / "pop_fallback",
        {"BMS - Full.key": 'SimSlapSwitch -1 0 0x1F 0 0 0 1 "LEFT WALL: SLAP"\n'},
    )
    (fallback_root / "User" / "Config" / "Unknown.pop").write_bytes(b"OtherKeyfile\x00")
    assert load_keybindings(fallback_root)["SimSlapSwitch"].combo_label == "S"
    orig_read_bytes = Path.read_bytes

    def _fail_pop(self: Path) -> bytes:
        if self.suffix == ".pop":
            raise OSError("locked")
        return orig_read_bytes(self)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Path, "read_bytes", _fail_pop)
        assert load_keybindings(pop_root)["SimSlapSwitch"].combo_label == "S"


def test_real_bms_full_keyfile_if_present() -> None:
    bms_dir = BmsSimPlugin().detect_install()
    keyfile = bms_dir / "User" / "Config" / "BMS - Full.key" if bms_dir is not None else None
    if keyfile is None or not keyfile.is_file():
        pytest.skip("Falcon BMS 4.38 keyfile not installed on this host")
    parsed = parse_keyfile_text(keyfile.read_text(encoding="utf-8", errors="replace"))
    assert len(parsed) >= 400
    assert parsed["SimCMSUp"].combo_label == "Alt+Home"
    assert parsed["SimSlapSwitch"].combo_label == "S"
    assert parsed["AFBrakesToggle"].combo_label == "B"
    assert parsed["SimSelectSRMOverride"].combo_label == "D"
    assert parsed["SimDropChaff"].combo_label == "Ctrl+,"
    assert parsed["SimDropFlare"].combo_label == "Ctrl+."
    assert parsed["SimEject"].combo_label == "Ctrl+E"
    assert parsed["OTWToggleFrameRate"].combo_label == "Alt+C, F"


def test_format_send_input_events() -> None:
    # Plain non-extended key
    b_key = BmsKeyBinding(callback="AFBrakesToggle", dik=0x30, mod_mask=0, combo_label="B")
    assert format_send_input_events(b_key) == [
        (0x30, False, False),
        (0x30, False, True),
    ]

    # Extended key with Alt modifier (0xC7 -> scancode 0x47, extended=True)
    cms_up = BmsKeyBinding(callback="SimCMSUp", dik=0xC7, mod_mask=4, combo_label="Alt+Home")
    assert format_send_input_events(cms_up) == [
        (0x38, False, False),
        (0x47, True, False),
        (0x47, True, True),
        (0x38, False, True),
    ]

    # Multi-modifier Ctrl+Alt+Shift+Q releases modifiers in reverse order
    multi = BmsKeyBinding(callback="Multi", dik=0x10, mod_mask=7)
    assert format_send_input_events(multi) == [
        (0x1D, False, False),
        (0x38, False, False),
        (0x2A, False, False),
        (0x10, False, False),
        (0x10, False, True),
        (0x2A, False, True),
        (0x38, False, True),
        (0x1D, False, True),
    ]

    # Combo prefix + main key (Alt+C, F)
    combo = BmsKeyBinding(callback="FPS", dik=0x21, mod_mask=0, combo_dik=0x2E, combo_mod=4)
    assert format_send_input_events(combo) == [
        (0x38, False, False),
        (0x2E, False, False),
        (0x2E, False, True),
        (0x38, False, True),
        (0x21, False, False),
        (0x21, False, True),
    ]

    # Unbound key produces empty sequence
    unbound = BmsKeyBinding(callback="None", dik=0)
    assert format_send_input_events(unbound) == []


def test_dispatch_key_events_releases_modifiers_on_error() -> None:
    emitted: list[tuple[int, bool, bool]] = []
    sleeps: list[float] = []

    # Normal sequence with hold_s > 0
    events = [
        (SCANCODE_LCTRL, False, False),
        (SCANCODE_LALT, False, False),
        (0x10, False, False),
        (0x10, False, True),
        (SCANCODE_LALT, False, True),
        (SCANCODE_LCTRL, False, True),
    ]
    _dispatch_key_events(
        events,
        lambda sc, ext, up: emitted.append((sc, ext, up)),
        hold_s=0.02,
        sleep=sleeps.append,
    )
    assert emitted == events
    assert sleeps == [0.02, 0.02, 0.02]

    # Orphan modifier keyup with hold_s=0 does not sleep or fail
    orphan_emitted: list[tuple[int, bool, bool]] = []
    _dispatch_key_events(
        [(SCANCODE_LCTRL, False, True)],
        lambda sc, ext, up: orphan_emitted.append((sc, ext, up)),
        hold_s=0.0,
        sleep=sleeps.append,
    )
    assert orphan_emitted == [(SCANCODE_LCTRL, False, True)]
    assert len(sleeps) == 3

    # Failure mid-stroke releases every pressed modifier in reverse order (ignoring cleanup OSError)
    recovery_log: list[tuple[int, bool, bool]] = []

    def flaky_emit(sc: int, ext: bool, up: bool) -> None:
        recovery_log.append((sc, ext, up))
        if sc == 0x10 and not up:
            raise OSError("SendInput interrupted")
        if sc == SCANCODE_LALT and up:
            raise OSError("cleanup release error")

    with pytest.raises(OSError, match="SendInput interrupted"):
        _dispatch_key_events(events, flaky_emit, hold_s=0.0)
    assert recovery_log == [
        (SCANCODE_LCTRL, False, False),
        (SCANCODE_LALT, False, False),
        (0x10, False, False),
        (SCANCODE_LALT, False, True),
        (SCANCODE_LCTRL, False, True),
    ]


def test_bms_sim_plugin_detect_and_running(tmp_path: Path) -> None:
    bms_root = _make_bms_dir(tmp_path, {"BMS - Full.key": _SAMPLE_FULL_KEY})
    missing_dir = tmp_path / "does_not_exist"

    plugin: SimPlugin = BmsSimPlugin(install_dir=bms_root, search_dirs=())
    assert plugin.sim_id == "bms"
    assert plugin.display_name == "Falcon BMS 4.38"
    assert plugin.detect_install() == bms_root

    p_search = BmsSimPlugin(install_dir=missing_dir, search_dirs=(missing_dir, bms_root))
    assert p_search.detect_install() == bms_root

    p_none = BmsSimPlugin(install_dir=None, search_dirs=(missing_dir,))
    assert p_none.detect_install() is None
    assert p_none.bindings() == {}

    shm: dict[str, bytes] = {}
    p_live = BmsSimPlugin(install_dir=bms_root, reader=lambda n, _s: shm.get(n))
    assert p_live.is_running() is False
    assert p_live.read_state() is None

    shm[SHM_FLIGHT_DATA] = b"\x00" * 10
    assert p_live.is_running() is False
    assert p_live.read_state() is None

    shm[SHM_FLIGHT_DATA] = bytes(BmsFlightData(z=-8000.0, kias=360.0, hsiBits=0))
    assert p_live.is_running() is True
    assert p_live.read_state() is None

    shm[SHM_INTELLIVIBE] = b"\x00" * 4
    assert p_live.is_running() is True

    shm[SHM_INTELLIVIBE] = bytes(BmsIntellivibeData(In3D=False, IsExitGame=False))
    assert p_live.is_running() is True
    assert p_live.read_state() is None

    shm[SHM_INTELLIVIBE] = bytes(BmsIntellivibeData(In3D=True, IsExitGame=True))
    assert p_live.is_running() is False
    assert p_live.read_state() is None


def test_bms_sim_plugin_read_state_and_session_rotation(tmp_path: Path) -> None:
    bms_root = _make_bms_dir(tmp_path, {"BMS - Full.key": _SAMPLE_FULL_KEY})
    shm: dict[str, bytes] = {
        SHM_FLIGHT_DATA: bytes(
            BmsFlightData(
                z=-8000.0, kias=360.0, hsiBits=HSIBIT_FLYING, ChaffCount=30.0, FlareCount=20.0
            )
        )
    }
    p_live = BmsSimPlugin(install_dir=bms_root, reader=lambda n, _s: shm.get(n))

    # HSIBIT_FLYING without Intellivibe enters session bms-3d-1 (MP fails closed without fd2)
    state = p_live.read_state()
    assert state is not None
    assert state[0].airborne is True
    assert state[0].session == "bms-3d-1"
    assert state[0].multiplayer is True

    # Short Intellivibe stays in same session
    shm[SHM_INTELLIVIBE] = b"\x00" * 4
    state_same = p_live.read_state()
    assert state_same is not None
    assert state_same[0].session == "bms-3d-1"

    # Leaving 3D (IsEndFlight) resets session tracking
    shm[SHM_INTELLIVIBE] = bytes(BmsIntellivibeData(In3D=True, IsEndFlight=True))
    assert p_live.read_state() is None

    # Re-entering 3D rotates session to bms-3d-2; currentTime drop rotates to bms-3d-3
    shm[SHM_FLIGHT_DATA2] = bytes(
        BmsFlightData2(
            AAUZ=-9500.0,
            cmdsMode=4,
            currentTime=200,
            pilotsOnline=0,
            miscBits=MISCBIT_RALT_VALID,
            RALT=-9100.0,
        )
    )
    shm[SHM_INTELLIVIBE] = bytes(BmsIntellivibeData(In3D=True, IsOnGround=False))
    state2 = p_live.read_state()
    assert state2 is not None
    assert state2[0].session == "bms-3d-2"
    assert state2[0].multiplayer is False
    assert state2[0].altitude_agl_ft == pytest.approx(9100.0)
    assert "CMDS AUTO" in state2[0].cockpit_notes

    shm[SHM_FLIGHT_DATA2] = bytes(
        BmsFlightData2(
            cmdsMode=4, currentTime=210, pilotsOnline=0, miscBits=MISCBIT_RALT_VALID, RALT=-9100.0
        )
    )
    state2b = p_live.read_state()
    assert state2b is not None
    assert state2b[0].session == "bms-3d-2"

    shm[SHM_FLIGHT_DATA2] = bytes(
        BmsFlightData2(
            cmdsMode=4, currentTime=15, pilotsOnline=0, miscBits=MISCBIT_RALT_VALID, RALT=-9100.0
        )
    )
    state3 = p_live.read_state()
    assert state3 is not None
    assert state3[0].session == "bms-3d-3"


def test_bms_sim_plugin_controls_safety_and_cms(tmp_path: Path) -> None:
    bms_root = _make_bms_dir(tmp_path, {"BMS - Full.key": _SAMPLE_FULL_KEY})
    sent: list[list[tuple[int, bool, bool]]] = []

    def fake_sender(events: Sequence[tuple[int, bool, bool]]) -> None:
        sent.append(list(events))

    sp_shm: dict[str, bytes] = {
        SHM_FLIGHT_DATA: bytes(BmsFlightData(kias=380.0, hsiBits=HSIBIT_FLYING)),
        SHM_FLIGHT_DATA2: bytes(
            BmsFlightData2(pilotsOnline=0, miscBits=MISCBIT_RALT_VALID, RALT=-5000.0)
        ),
        SHM_INTELLIVIBE: bytes(BmsIntellivibeData(In3D=True)),
    }

    def sp_reader(name: str, _size: int) -> bytes | None:
        return sp_shm.get(name)

    plugin = BmsSimPlugin(install_dir=bms_root, reader=sp_reader, sender=fake_sender)

    # list_controls searches via control_index and caches bindings
    cms_hits = plugin.list_controls("cms", limit=10)
    assert any(e.identifier == "SimCMSUp" and e.bindings == ("Alt+Home",) for e in cms_hits)
    gear_hits = plugin.list_controls("landing gear", limit=5)
    assert any(e.identifier == "SimZeroCategory" and e.category == "BMS" for e in gear_hits)
    eject_hits = plugin.list_controls("eject", limit=5)
    assert any(e.identifier == "SimEject" and "blocked" in e.unavailable for e in eject_hits)
    fuel_hits = plugin.list_controls("master fuel", limit=5)
    assert any(
        e.identifier == "SimToggleMasterFuel" and "blocked" in e.unavailable for e in fuel_hits
    )

    # Empty combo_label binding renders empty bindings tuple
    plugin._bindings_cache = {
        **plugin.bindings(),
        "SimBlankLabel": BmsKeyBinding(callback="SimBlankLabel", dik=0x10, combo_label=""),
    }
    blank_hits = plugin.list_controls("SimBlankLabel", limit=5)
    assert blank_hits[0].bindings == ()

    # execute_control exact, prefixed, case-insensitive, and by description
    msg1 = plugin.execute_control("SimCMSUp")
    assert "SimCMSUp" in msg1
    assert "Alt+Home" in msg1
    msg2 = plugin.execute_control("bms:simcmsup")
    assert "SimCMSUp" in msg2
    msg3 = plugin.execute_control("TQS: SPD BRAKE Switch - Toggle")
    assert "AFBrakesToggle" in msg3
    assert len(sent) == 3
    assert sent[0] == [
        (0x38, False, False),
        (0x47, True, False),
        (0x47, True, True),
        (0x38, False, True),
    ]
    assert sent[2] == [(0x30, False, False), (0x30, False, True)]

    # Destructive controls (eject, jettison, fuel/engine cutoff, idle detent) blocked cleanly
    sent.clear()
    for dangerous in (
        "SimEject",
        "bms:SimEject",
        "SimEjectNoDelay",
        "SimEmergencyJettison",
        "SimToggleMasterFuel",
        "FUEL: MASTER Switch - Toggle",
        "SimMasterFuelOff",
        "SimFuelPumpOff",
        "SimFuelDump",
        "SimThrottleIdleDetentLeftToggle",
        "SimThrottleIdleDetentBack",
        "SetLeftThrottleIdleCutOffDetent",
        "SimEngFeedOff",
        "CustomFuelCutoff",
    ):
        with pytest.raises(ValueError, match="Blocked destructive BMS control"):
            plugin.execute_control(dangerous)
    assert sent == []

    # Unknown control raises ValueError
    with pytest.raises(ValueError, match="Unknown or unbound BMS control"):
        plugin.execute_control("SimDoesNotExist")

    # dispense_cms selection across actions and threat flags
    assert "No BMS countermeasures" in plugin.dispense_cms("none", ThreatState())
    assert sent == []

    assert "SimCMSUp" in plugin.dispense_cms("chaff", ThreatState(radar_lock=True))
    assert "SimSlapSwitch" in plugin.dispense_cms("both", ThreatState(missile_launch=True))
    assert "SimCMSUp" in plugin.dispense_cms("both", ThreatState(missile_launch=False))
    assert "SimDropFlare" in plugin.dispense_cms("flare", ThreatState(ir_threat=True))
    assert "SimSlapSwitch" in plugin.dispense_cms("flare", ThreatState(ir_threat=False))
    assert len(sent) == 5

    # Fallback when only SimDropChaff is bound
    minimal_root = _make_bms_dir(
        tmp_path / "min",
        {"BMS - Full.key": 'SimDropChaff -1 0 0x33 2 0 0 1 "CKPIT: Drop Chaff"\n'},
    )
    p_min = BmsSimPlugin(install_dir=minimal_root, reader=sp_reader, sender=fake_sender)
    assert "SimDropChaff" in p_min.dispense_cms("chaff", ThreatState(radar_lock=True))

    # Raises ValueError when no CMS control is bound at all
    p_empty = BmsSimPlugin(
        install_dir=tmp_path / "none",
        search_dirs=(),
        reader=sp_reader,
        sender=fake_sender,
    )
    with pytest.raises(ValueError, match="No bound BMS countermeasure control"):
        p_empty.dispense_cms("both", ThreatState(missile_launch=True))


def test_bms_sim_plugin_blocks_multiplayer_and_propagates_unfocused_error(tmp_path: Path) -> None:
    bms_root = _make_bms_dir(tmp_path, {"BMS - Full.key": _SAMPLE_FULL_KEY})
    sent: list[list[tuple[int, bool, bool]]] = []
    shm: dict[str, bytes] = {
        SHM_FLIGHT_DATA: bytes(BmsFlightData(kias=380.0, hsiBits=HSIBIT_FLYING)),
        SHM_FLIGHT_DATA2: bytes(
            BmsFlightData2(pilotsOnline=3, miscBits=MISCBIT_RALT_VALID, RALT=-5000.0)
        ),
        SHM_INTELLIVIBE: bytes(BmsIntellivibeData(In3D=True)),
    }

    plugin = BmsSimPlugin(
        install_dir=bms_root,
        reader=lambda name, _size: shm.get(name),
        sender=lambda events: sent.append(list(events)),
    )
    with pytest.raises(DcsctlError, match="Blocked in Falcon BMS multiplayer"):
        plugin.execute_control("SimCMSUp")
    with pytest.raises(DcsctlError, match="Blocked in Falcon BMS multiplayer"):
        plugin.dispense_cms("chaff", ThreatState(radar_lock=True))
    assert sent == []

    # Switching to single-player (pilotsOnline == 0) permits execution
    shm[SHM_FLIGHT_DATA2] = bytes(
        BmsFlightData2(pilotsOnline=0, miscBits=MISCBIT_RALT_VALID, RALT=-5000.0)
    )
    assert "SimCMSUp" in plugin.dispense_cms("chaff", ThreatState(radar_lock=True))
    assert len(sent) == 1

    # Unfocused window sender raises DcsctlError (IoError) so AutoCmsController does not succeed
    def unfocused_sender(_events: Sequence[tuple[int, bool, bool]]) -> None:
        raise IoError("Falcon BMS window is not focused; skipping key input.")

    p_unfocused = BmsSimPlugin(
        install_dir=bms_root,
        reader=lambda name, _size: shm.get(name),
        sender=unfocused_sender,
    )
    with pytest.raises(DcsctlError, match="not focused"):
        p_unfocused.dispense_cms("both", ThreatState(missile_launch=True))


def test_bms_sim_plugin_eager_destructive_mode(tmp_path: Path) -> None:
    bms_root = _make_bms_dir(tmp_path, {"BMS - Full.key": _SAMPLE_FULL_KEY})
    sent: list[list[tuple[int, bool, bool]]] = []
    sp_shm: dict[str, bytes] = {
        SHM_FLIGHT_DATA: bytes(BmsFlightData(kias=380.0, hsiBits=HSIBIT_FLYING)),
        SHM_FLIGHT_DATA2: bytes(
            BmsFlightData2(pilotsOnline=0, miscBits=MISCBIT_RALT_VALID, RALT=-5000.0)
        ),
        SHM_INTELLIVIBE: bytes(BmsIntellivibeData(In3D=True)),
    }
    plugin = BmsSimPlugin(
        install_dir=bms_root,
        reader=lambda n, _s: sp_shm.get(n),
        sender=lambda events: sent.append(list(events)),
    )
    eager_eject = plugin.list_controls("eject", limit=5, allow_destructive=True)
    assert any(e.identifier == "SimEject" and e.unavailable == "" for e in eager_eject)
    assert "SimEject" in plugin.execute_control("SimEject", allow_destructive=True)
    assert len(sent) == 1

    # Offline / unavailable SHM state fails closed on execute_control and dispense_cms.
    offline_plugin = BmsSimPlugin(
        install_dir=bms_root,
        reader=lambda _n, _s: None,
        sender=lambda events: sent.append(list(events)),
    )
    with pytest.raises(DcsctlError, match="unavailable"):
        offline_plugin.execute_control("SimCMSUp")
    with pytest.raises(DcsctlError, match="unavailable"):
        offline_plugin.dispense_cms("chaff", ThreatState(radar_lock=True))

    # Focus lost mid-chord aborts dispatch safely and releases already-pressed keys.
    from unittest.mock import MagicMock  # noqa: PLC0415

    fg_seq = iter([True, False])
    dispatched_flags: list[tuple[int, int]] = []

    def _record_one(_u: Any, _vk: int, sc: int, fl: int) -> None:
        dispatched_flags.append((sc, fl))

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_win32_input, "_require_focused_user32", lambda _img, _fg: MagicMock())
        mp.setattr(_win32_input, "_send_one_key", _record_one)
        with pytest.raises(IoError, match="lost foreground focus"):
            _win32_input.send_scancode_events(
                "Falcon BMS.exe",
                [
                    (0x1D, False, False),
                    (0x1E, False, False),
                    (0x1E, False, True),
                    (0x1D, False, True),
                ],
                frozenset({0x1D}),
                hold_s=0.0,
                is_foreground=lambda _n: next(fg_seq),
            )
    # First keydown pressed 0x1D, second keydown lost focus -> finally released 0x1D (KEYUP).
    assert dispatched_flags[0][0] == 0x1D
    assert dispatched_flags[-1] == (
        0x1D,
        _win32_input._KEYEVENTF_SCANCODE | _win32_input._KEYEVENTF_KEYUP,
    )


def test_win32_input_process_running(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ctypes.sizeof(_win32_input._Input) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    monkeypatch.setattr(sys, "platform", "linux")
    assert _win32_input.is_process_running("Falcon BMS.exe") is False

    monkeypatch.setattr(sys, "platform", "win32")
    closed: list[int] = []
    procs: list[str] = []
    snap_val: list[int | None] = [0]
    idx = [0]

    def _first(_snap: int, ref: Any) -> int:
        if not procs:
            return 0
        ref._obj.sz_exe_file = procs[0]
        return 1

    def _next(_snap: int, ref: Any) -> int:
        idx[0] += 1
        if idx[0] >= len(procs):
            return 0
        ref._obj.sz_exe_file = procs[idx[0]]
        return 1

    def _close(handle: int) -> int:
        closed.append(handle)
        return 1

    fake_k32 = types.SimpleNamespace(
        CreateToolhelp32Snapshot=lambda _f, _p: snap_val[0],
        Process32FirstW=_first,
        Process32NextW=_next,
        CloseHandle=_close,
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda _n, **_k: fake_k32, raising=False)

    assert _win32_input.is_process_running("Falcon BMS.exe") is False
    snap_val[0] = _win32_input._INVALID_HANDLE_VALUE
    assert _win32_input.is_process_running("Falcon BMS.exe") is False

    snap_val[0] = 77
    assert _win32_input.is_process_running("Falcon BMS.exe") is False
    assert closed == [77]

    procs[:] = ["explorer.exe", "Falcon BMS.exe"]
    idx[0] = 0
    assert _win32_input.is_process_running("falcon bms.exe") is True
    idx[0] = 0
    assert _win32_input.is_process_running("missing.exe") is False


def test_win32_input_foreground_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert _win32_input.is_foreground_process("Falcon BMS.exe") is False
    assert is_bms_foreground_win32() is False

    monkeypatch.setattr(sys, "platform", "win32")
    closed: list[int] = []
    fg_state: dict[str, Any] = {
        "hwnd": 0,
        "pid": 0,
        "proc": 0,
        "query_ok": 0,
        "image": "",
    }

    def _get_pid(_hwnd: int, pid_ref: Any) -> int:
        pid_ref._obj.value = fg_state["pid"]
        return 1

    def _query_name(_proc: int, _flags: int, buf: Any, _size_ref: Any) -> int:
        if not fg_state["query_ok"]:
            return 0
        buf.value = fg_state["image"]
        return 1

    def _close(handle: int) -> int:
        closed.append(handle)
        return 1

    fake_k32 = types.SimpleNamespace(
        OpenProcess=lambda _a, _i, _p: fg_state["proc"],
        QueryFullProcessImageNameW=_query_name,
        CloseHandle=_close,
    )
    fake_u32 = types.SimpleNamespace(
        GetForegroundWindow=lambda: fg_state["hwnd"],
        GetWindowThreadProcessId=_get_pid,
    )
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda name, **_k: fake_k32 if name == "kernel32" else fake_u32,
        raising=False,
    )

    assert _win32_input.is_foreground_process("falcon bms.exe") is False
    fg_state["hwnd"] = 10
    assert _win32_input.is_foreground_process("falcon bms.exe") is False
    fg_state["pid"] = 500
    assert _win32_input.is_foreground_process("falcon bms.exe") is False
    fg_state["proc"] = 88
    assert _win32_input.is_foreground_process("falcon bms.exe") is False
    assert closed[-1] == 88
    fg_state["query_ok"] = 1
    fg_state["image"] = r"C:\Falcon BMS 4.38\Bin\x64\Falcon BMS.exe"
    assert is_bms_foreground_win32() is True
    assert _win32_input.is_foreground_process("other.exe") is False


def test_win32_input_send_scancode_events_and_bms_wrapper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(OSError, match="only supported on Windows"):
        _win32_input.send_scancode_events("falcon bms.exe", [], frozenset())

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(_win32_input, "is_foreground_process", lambda _n: False)
    with pytest.raises(IoError, match="not focused"):
        _win32_input.send_scancode_events("falcon bms.exe", [], frozenset())

    monkeypatch.setattr(bms_mod, "is_bms_foreground_win32", lambda: False)
    with pytest.raises(IoError, match="not focused"):
        send_key_events([(0x30, False, False)])

    sent_inputs: list[tuple[int, int, int]] = []
    fail_on: set[tuple[int, int]] = set()

    def _fake_send(_n: int, inp_ref: Any, _size: int) -> int:
        ki = inp_ref._obj.union.ki
        sent_inputs.append((ki.w_vk, ki.w_scan, ki.dw_flags))
        if (ki.w_scan, ki.dw_flags) in fail_on:
            return 0
        return 1

    fake_u32 = types.SimpleNamespace(
        MapVirtualKeyW=lambda vk, _mode: vk,
        SendInput=_fake_send,
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda _n, **_k: fake_u32, raising=False)
    sleeps: list[float] = []
    monkeypatch.setattr("dcsctl.sims._win32_input.time.sleep", sleeps.append)
    monkeypatch.setattr(bms_mod, "is_bms_foreground_win32", lambda: True)

    events = [
        (SCANCODE_LALT, False, False),
        (0x47, True, False),
        (0x47, True, True),
        (SCANCODE_LALT, False, True),
    ]
    send_key_events(events, hold_s=0.01)
    assert sent_inputs == [
        (0, SCANCODE_LALT, _win32_input._KEYEVENTF_SCANCODE),
        (0, 0x47, _win32_input._KEYEVENTF_SCANCODE | _win32_input._KEYEVENTF_EXTENDEDKEY),
        (
            0,
            0x47,
            _win32_input._KEYEVENTF_SCANCODE
            | _win32_input._KEYEVENTF_EXTENDEDKEY
            | _win32_input._KEYEVENTF_KEYUP,
        ),
        (0, SCANCODE_LALT, _win32_input._KEYEVENTF_SCANCODE | _win32_input._KEYEVENTF_KEYUP),
    ]
    assert sleeps == [0.01, 0.01]

    # Empty event sequence does not sleep or emit.
    sent_inputs.clear()
    _win32_input.dispatch_key_events([], lambda *_a: None, hold_s=0.01)
    assert sent_inputs == []

    # SendInput failure triggers modifier release in finally.
    fail_on.add((0x47, _win32_input._KEYEVENTF_SCANCODE | _win32_input._KEYEVENTF_EXTENDEDKEY))
    with pytest.raises(OSError, match="SendInput failed"):
        send_key_events(events, hold_s=0.0)
    assert sent_inputs[-1] == (
        0,
        SCANCODE_LALT,
        _win32_input._KEYEVENTF_SCANCODE | _win32_input._KEYEVENTF_KEYUP,
    )


def test_sim_registry_uses_install_markers_and_lazy_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ast  # noqa: PLC0415

    # Lazy-loading invariant: neither sims/__init__.py nor sim_registry.py statically imports
    # _win32_input, bms, or nuclear_option.
    for rel in ("sims/__init__.py", "adapters/sim_registry.py"):
        mod_path = Path(bms_mod.__file__).parent.parent / rel
        tree = ast.parse(mod_path.read_text(encoding="utf-8"))
        imported = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        } | {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        assert not (imported & {"_win32_input", "bms", "nuclear_option", "dcsctl.sims.bms"})

    assert sim_registry.available_sim_ids() == ("dcs", "bms", "nuclear_option")
    assert set(SIM_INSTALL_SPECS) == {"bms", "nuclear_option"}
    sim_registry.clear_plugin_cache()
    assert sim_registry.load_plugin("dcs") is None

    # Empty dirs without required install markers are NOT detected.
    bms_empty = tmp_path / "bms_empty"
    bms_valid = tmp_path / "bms_valid"
    no_empty = tmp_path / "no_empty"
    no_valid = tmp_path / "no_valid"
    bms_empty.mkdir()
    (bms_valid / "User" / "Config").mkdir(parents=True)
    no_empty.mkdir()
    no_valid.mkdir()
    (no_valid / "NuclearOption.exe").write_bytes(b"")

    monkeypatch.setattr(
        sim_registry,
        "SIM_INSTALL_SPECS",
        {
            "bms": ((str(bms_empty), "User/Config"), (str(bms_valid), "User/Config")),
            "nuclear_option": (
                (str(no_empty), "NuclearOption.exe"),
                (str(no_valid), "NuclearOption.exe"),
            ),
        },
    )
    detected = sim_registry.detect_installed_sims(tmp_path)
    assert detected == {"dcs": tmp_path, "bms": bms_valid, "nuclear_option": no_valid}
    assert sim_registry.detect_installed_sims(None)["dcs"] is None

    monkeypatch.setattr(
        sim_registry,
        "SIM_INSTALL_SPECS",
        {
            "bms": ((str(bms_empty), "User/Config"),),
            "nuclear_option": ((str(no_empty), "NuclearOption.exe"),),
        },
    )
    assert sim_registry.detect_installed_sims(tmp_path / "nope") == {
        "dcs": None,
        "bms": None,
        "nuclear_option": None,
    }

    # load_plugin caches and handles ImportError; active_optional_sim returns first live sim.
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name, pkg=None: (
            (_ for _ in ()).throw(ImportError("no"))
            if name == "dcsctl.sims.bms"
            else real_import(name, pkg)
        ),
    )
    assert sim_registry.load_plugin("bms") is None
    assert sim_registry.active_optional_sim(("dcs", "bms")) is None

    monkeypatch.setattr(importlib, "import_module", real_import)
    plug = sim_registry.load_plugin("bms")
    assert plug is not None
    assert sim_registry.load_plugin("bms") is plug
    sim_registry.clear_plugin_cache()

    live = types.SimpleNamespace(
        sim_id="bms",
        read_state=lambda: (FlightContext(sim="bms"), ThreatState()),
    )
    idle = types.SimpleNamespace(sim_id="nuclear_option", read_state=lambda: None)
    monkeypatch.setattr(sim_registry, "load_plugin", lambda sid: live if sid == "bms" else idle)
    active = sim_registry.active_optional_sim(("dcs", "nuclear_option", "bms"))
    assert active is not None
    assert active[0] is live


def test_dcs_runtime_fresh_bridge_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert dcs_runtime.fresh_bridge_status(tmp_path, now=100.0) is None

    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", lambda _p: int(90.0 * 1e9))
    assert dcs_runtime.fresh_bridge_status(tmp_path, max_age_s=3.0, now=100.0) is None

    monkeypatch.setattr(dcs_runtime, "status_mtime_ns", lambda _p: int(99.0 * 1e9))
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: {})
    assert dcs_runtime.fresh_bridge_status(tmp_path, max_age_s=3.0, now=100.0) is None

    monkeypatch.setattr(
        dcs_runtime, "bridge_status", lambda _p: {"aircraft": "F-16C_50", "session": "s1"}
    )
    assert dcs_runtime.fresh_bridge_status(tmp_path, max_age_s=3.0, now=100.0) == {
        "aircraft": "F-16C_50",
        "session": "s1",
    }

    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.time", lambda: 100.0)
    assert dcs_runtime.fresh_bridge_status(tmp_path) == {
        "aircraft": "F-16C_50",
        "session": "s1",
    }
