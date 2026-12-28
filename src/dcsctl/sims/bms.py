# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional modular Falcon BMS 4.38 simulator plugin (shared memory + keyfile + SendInput)."""

from __future__ import annotations

import ctypes
import math
import re
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from dcsctl.core.assists import CmsActionKind, FlightContext, SimId, ThreatState
from dcsctl.core.control_index import ControlEntry, search_entries
from dcsctl.core.models import StrictModel
from dcsctl.core.semantic_guard import evaluate_repeat_guard, is_destructive_request
from dcsctl.sims import (
    SIM_INSTALL_SPECS,
    _win32_input,
    discover_sim_install,
    guard_singleplayer_unpaused,
    strip_sim_prefix,
)

SHM_FLIGHT_DATA = "FalconSharedMemoryArea"
SHM_FLIGHT_DATA2 = "FalconSharedMemoryArea2"
SHM_INTELLIVIBE = "FalconIntellivibeSharedMemoryArea"

MAX_RWR_OBJECTS = 40
LIGHTBIT_MASTER_CAUTION = 0x1
LIGHTBIT_ONGROUND = 0x10
LIGHTBIT_ECM = 0x4000000
LIGHTBIT2_LAUNCH = 0x2
LIGHTBIT3_ONGROUND = 0x1000
LIGHTBIT3_SPEEDBRAKE = 0x800000
HSIBIT_FLYING = 0x80000000
MISCBIT_RALT_VALID = 0x01

NAV_MODE_LABELS: dict[int, str] = {
    0: "ILS/TCN",
    1: "TCN",
    2: "NAV",
    3: "ILS/NAV",
}

_RWRINFO_SIZE = 512
_CALLSIGN_LEN = 12
_MAX_CALLSIGNS = 32
_RTT_NO_OF_AREAS = 7

MOD_SHIFT = 0x1
MOD_CTRL = 0x2
MOD_ALT = 0x4

SCANCODE_LSHIFT = 0x2A
SCANCODE_LCTRL = 0x1D
SCANCODE_LALT = 0x38
_MODIFIER_SCANCODES: frozenset[int] = frozenset({SCANCODE_LSHIFT, SCANCODE_LCTRL, SCANCODE_LALT})
_BMS_PROCESS_NAME = "falcon bms.exe"

_UNBOUND_DIK = 0xFFFFFFFF

_MODIFIER_SPECS: tuple[tuple[int, int, str], ...] = (
    (MOD_CTRL, SCANCODE_LCTRL, "Ctrl"),
    (MOD_ALT, SCANCODE_LALT, "Alt"),
    (MOD_SHIFT, SCANCODE_LSHIFT, "Shift"),
)

CMDS_MODE_LABELS: dict[int, str] = {
    0: "OFF",
    1: "STBY",
    2: "MAN",
    3: "SEMI",
    4: "AUTO",
    5: "BYP",
}

DEFAULT_BMS_DIRS: tuple[Path, ...] = tuple(Path(cand) for cand, _ in SIM_INSTALL_SPECS["bms"])
_BMS_INSTALL_MARKER: str = SIM_INSTALL_SPECS["bms"][0][1]

_BMS_AIRCRAFT_BY_ACD: dict[int, str] = {
    30: "FA-18C_hornet",
    32: "FA-18C_hornet",
    33: "FA-18C_hornet",
}

_KEYFILE_NAMES: tuple[str, ...] = (
    "BMS - Full.key",
    "BMS - Flightdeck.key",
    "BMS - Auto.key",
)

_BLOCKED_CALLBACKS: frozenset[str] = frozenset(
    {
        "simeject",
        "simejectnodelay",
        "simemergencyjettison",
        "simewsjett",
        "simtogglemasterfuel",
        "simmasterfueloff",
        "simfuelpumpoff",
        "simfueldump",
        "simengfeedoff",
    }
)

_BLOCKED_CALLBACK_RE = re.compile(
    r"(?:^simthrottleidledetent|idlecutoff|engfeedoff|(?:fuel|engine)(?:cut|shut)off)",
    re.IGNORECASE,
)

_KEYFILE_LINE_RE = re.compile(
    r"^(\S+)\s+(-?\d+)\s+(-?\d+)\s+(0[xX][0-9A-Fa-f]+|-?\d+)\s+(\d+)\s+"
    r'(0[xX][0-9A-Fa-f]+|-?\d+)\s+(\d+)\s+(-?\d+)\s+"(.*)"\s*$'
)

_DED_GLYPH_MAP: dict[int, str] = {
    0x01: "^",
    0x02: "*",
    0x03: "deg",
}

_BMS_RWR_SYMBOLS: dict[int, str] = {
    22: "Fighter",
    46: "MiG-29/Fighter",
    56: "F-16",
    64: "F-15",
    98: "EWR/Search",
    100: "Search Radar",
    102: "SA-2",
    103: "SA-3",
    104: "SA-4",
    105: "SA-5",
    106: "SA-6",
    108: "SA-8",
    110: "SA-10",
    111: "SA-11",
    115: "SA-15",
    117: "SA-17",
    130: "Ship",
    140: "AWACS",
}

DIK_NAMES: dict[int, str] = {
    0x01: "Esc",
    0x02: "1",
    0x03: "2",
    0x04: "3",
    0x05: "4",
    0x06: "5",
    0x07: "6",
    0x08: "7",
    0x09: "8",
    0x0A: "9",
    0x0B: "0",
    0x0C: "-",
    0x0D: "=",
    0x0E: "Backspace",
    0x0F: "Tab",
    0x10: "Q",
    0x11: "W",
    0x12: "E",
    0x13: "R",
    0x14: "T",
    0x15: "Y",
    0x16: "U",
    0x17: "I",
    0x18: "O",
    0x19: "P",
    0x1A: "[",
    0x1B: "]",
    0x1C: "Enter",
    0x1D: "LCtrl",
    0x1E: "A",
    0x1F: "S",
    0x20: "D",
    0x21: "F",
    0x22: "G",
    0x23: "H",
    0x24: "J",
    0x25: "K",
    0x26: "L",
    0x27: ";",
    0x28: "'",
    0x29: "`",
    0x2A: "LShift",
    0x2B: "\\",
    0x2C: "Z",
    0x2D: "X",
    0x2E: "C",
    0x2F: "V",
    0x30: "B",
    0x31: "N",
    0x32: "M",
    0x33: ",",
    0x34: ".",
    0x35: "/",
    0x36: "RShift",
    0x37: "Num*",
    0x38: "LAlt",
    0x39: "Space",
    0x3A: "CapsLock",
    0x3B: "F1",
    0x3C: "F2",
    0x3D: "F3",
    0x3E: "F4",
    0x3F: "F5",
    0x40: "F6",
    0x41: "F7",
    0x42: "F8",
    0x43: "F9",
    0x44: "F10",
    0x45: "NumLock",
    0x46: "ScrollLock",
    0x47: "Num7",
    0x48: "Num8",
    0x49: "Num9",
    0x4A: "Num-",
    0x4B: "Num4",
    0x4C: "Num5",
    0x4D: "Num6",
    0x4E: "Num+",
    0x4F: "Num1",
    0x50: "Num2",
    0x51: "Num3",
    0x52: "Num0",
    0x53: "Num.",
    0x57: "F11",
    0x58: "F12",
    0x9C: "NumEnter",
    0x9D: "RCtrl",
    0xB5: "Num/",
    0xB7: "PrintScreen",
    0xB8: "RAlt",
    0xC5: "Pause",
    0xC7: "Home",
    0xC8: "Up",
    0xC9: "PageUp",
    0xCB: "Left",
    0xCD: "Right",
    0xCF: "End",
    0xD0: "Down",
    0xD1: "PageDown",
    0xD2: "Insert",
    0xD3: "Delete",
}

ShmReader = Callable[[str, int], bytes | None]
KeySender = Callable[[Sequence[tuple[int, bool, bool]]], None]


class BmsKeyBinding(StrictModel):
    """One parsed Falcon BMS keyboard binding from a .key file."""

    callback: str
    dik: int
    mod_mask: int = 0
    combo_dik: int = 0
    combo_mod: int = 0
    description: str = ""
    combo_label: str = ""


class BmsFlightData(ctypes.Structure):
    """MSVC-aligned FalconSharedMemoryArea layout (1920 bytes, FlightData.h v118)."""

    x: float
    y: float
    z: float
    xDot: float  # noqa: N815
    yDot: float  # noqa: N815
    zDot: float  # noqa: N815
    alpha: float
    beta: float
    gamma: float
    pitch: float
    roll: float
    yaw: float
    mach: float
    kias: float
    vt: float
    gs: float
    windOffset: float  # noqa: N815
    nozzlePos: float  # noqa: N815
    internalFuel: float  # noqa: N815
    externalFuel: float  # noqa: N815
    fuelFlow: float  # noqa: N815
    rpm: float
    ftit: float
    gearPos: float  # noqa: N815
    speedBrake: float  # noqa: N815
    epuFuel: float  # noqa: N815
    oilPressure: float  # noqa: N815
    lightBits: int  # noqa: N815
    headPitch: float  # noqa: N815
    headRoll: float  # noqa: N815
    headYaw: float  # noqa: N815
    lightBits2: int  # noqa: N815
    lightBits3: int  # noqa: N815
    ChaffCount: float
    FlareCount: float
    NoseGearPos: float
    LeftGearPos: float
    RightGearPos: float
    AdiIlsHorPos: float
    AdiIlsVerPos: float
    courseState: int  # noqa: N815
    headingState: int  # noqa: N815
    totalStates: int  # noqa: N815
    courseDeviation: float  # noqa: N815
    desiredCourse: float  # noqa: N815
    distanceToBeacon: float  # noqa: N815
    bearingToBeacon: float  # noqa: N815
    currentHeading: float  # noqa: N815
    desiredHeading: float  # noqa: N815
    deviationLimit: float  # noqa: N815
    halfDeviationLimit: float  # noqa: N815
    localizerCourse: float  # noqa: N815
    airbaseX: float  # noqa: N815
    airbaseY: float  # noqa: N815
    totalValues: float  # noqa: N815
    TrimPitch: float
    TrimRoll: float
    TrimYaw: float
    hsiBits: int  # noqa: N815
    DEDLines: ctypes.Array[ctypes.Array[ctypes.c_char]]
    Invert: ctypes.Array[ctypes.Array[ctypes.c_char]]
    PFLLines: ctypes.Array[ctypes.Array[ctypes.c_char]]
    PFLInvert: ctypes.Array[ctypes.Array[ctypes.c_char]]
    UFCTChan: int
    AUXTChan: int
    RwrObjectCount: int
    RWRsymbol: ctypes.Array[ctypes.c_int32]
    bearing: ctypes.Array[ctypes.c_float]
    missileActivity: ctypes.Array[ctypes.c_uint32]  # noqa: N815
    missileLaunch: ctypes.Array[ctypes.c_uint32]  # noqa: N815
    selected: ctypes.Array[ctypes.c_uint32]
    lethality: ctypes.Array[ctypes.c_float]
    newDetection: ctypes.Array[ctypes.c_uint32]  # noqa: N815
    fwd: float
    aft: float
    total: float
    VersionNum: int
    headX: float  # noqa: N815
    headY: float  # noqa: N815
    headZ: float  # noqa: N815
    MainPower: int

    _fields_ = (
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("z", ctypes.c_float),
        ("xDot", ctypes.c_float),
        ("yDot", ctypes.c_float),
        ("zDot", ctypes.c_float),
        ("alpha", ctypes.c_float),
        ("beta", ctypes.c_float),
        ("gamma", ctypes.c_float),
        ("pitch", ctypes.c_float),
        ("roll", ctypes.c_float),
        ("yaw", ctypes.c_float),
        ("mach", ctypes.c_float),
        ("kias", ctypes.c_float),
        ("vt", ctypes.c_float),
        ("gs", ctypes.c_float),
        ("windOffset", ctypes.c_float),
        ("nozzlePos", ctypes.c_float),
        ("internalFuel", ctypes.c_float),
        ("externalFuel", ctypes.c_float),
        ("fuelFlow", ctypes.c_float),
        ("rpm", ctypes.c_float),
        ("ftit", ctypes.c_float),
        ("gearPos", ctypes.c_float),
        ("speedBrake", ctypes.c_float),
        ("epuFuel", ctypes.c_float),
        ("oilPressure", ctypes.c_float),
        ("lightBits", ctypes.c_uint32),
        ("headPitch", ctypes.c_float),
        ("headRoll", ctypes.c_float),
        ("headYaw", ctypes.c_float),
        ("lightBits2", ctypes.c_uint32),
        ("lightBits3", ctypes.c_uint32),
        ("ChaffCount", ctypes.c_float),
        ("FlareCount", ctypes.c_float),
        ("NoseGearPos", ctypes.c_float),
        ("LeftGearPos", ctypes.c_float),
        ("RightGearPos", ctypes.c_float),
        ("AdiIlsHorPos", ctypes.c_float),
        ("AdiIlsVerPos", ctypes.c_float),
        ("courseState", ctypes.c_int32),
        ("headingState", ctypes.c_int32),
        ("totalStates", ctypes.c_int32),
        ("courseDeviation", ctypes.c_float),
        ("desiredCourse", ctypes.c_float),
        ("distanceToBeacon", ctypes.c_float),
        ("bearingToBeacon", ctypes.c_float),
        ("currentHeading", ctypes.c_float),
        ("desiredHeading", ctypes.c_float),
        ("deviationLimit", ctypes.c_float),
        ("halfDeviationLimit", ctypes.c_float),
        ("localizerCourse", ctypes.c_float),
        ("airbaseX", ctypes.c_float),
        ("airbaseY", ctypes.c_float),
        ("totalValues", ctypes.c_float),
        ("TrimPitch", ctypes.c_float),
        ("TrimRoll", ctypes.c_float),
        ("TrimYaw", ctypes.c_float),
        ("hsiBits", ctypes.c_uint32),
        ("DEDLines", (ctypes.c_char * 26) * 5),
        ("Invert", (ctypes.c_char * 26) * 5),
        ("PFLLines", (ctypes.c_char * 26) * 5),
        ("PFLInvert", (ctypes.c_char * 26) * 5),
        ("UFCTChan", ctypes.c_int32),
        ("AUXTChan", ctypes.c_int32),
        ("RwrObjectCount", ctypes.c_int32),
        ("RWRsymbol", ctypes.c_int32 * MAX_RWR_OBJECTS),
        ("bearing", ctypes.c_float * MAX_RWR_OBJECTS),
        ("missileActivity", ctypes.c_uint32 * MAX_RWR_OBJECTS),
        ("missileLaunch", ctypes.c_uint32 * MAX_RWR_OBJECTS),
        ("selected", ctypes.c_uint32 * MAX_RWR_OBJECTS),
        ("lethality", ctypes.c_float * MAX_RWR_OBJECTS),
        ("newDetection", ctypes.c_uint32 * MAX_RWR_OBJECTS),
        ("fwd", ctypes.c_float),
        ("aft", ctypes.c_float),
        ("total", ctypes.c_float),
        ("VersionNum", ctypes.c_int32),
        ("headX", ctypes.c_float),
        ("headY", ctypes.c_float),
        ("headZ", ctypes.c_float),
        ("MainPower", ctypes.c_int32),
    )


class BmsFlightData2(ctypes.Structure):
    """MSVC-aligned FalconSharedMemoryArea2 prefix through RALT (1120 bytes)."""

    nozzlePos2: float  # noqa: N815
    rpm2: float
    ftit2: float
    oilPressure2: float  # noqa: N815
    navMode: int  # noqa: N815
    AAUZ: float
    tacanInfo: bytes  # noqa: N815
    AltCalReading: int
    altBits: int  # noqa: N815
    powerBits: int  # noqa: N815
    blinkBits: int  # noqa: N815
    cmdsMode: int  # noqa: N815
    uhf_panel_preset: int
    uhf_panel_frequency: int
    cabinAlt: float  # noqa: N815
    hydPressureA: float  # noqa: N815
    hydPressureB: float  # noqa: N815
    currentTime: int  # noqa: N815
    vehicleACD: int  # noqa: N815
    VersionNum: int
    fuelFlow2: float  # noqa: N815
    RwrInfo: bytes
    lefPos: float  # noqa: N815
    tefPos: float  # noqa: N815
    vtolPos: float  # noqa: N815
    pilotsOnline: int  # noqa: N815
    pilotsCallsign: ctypes.Array[ctypes.Array[ctypes.c_char]]  # noqa: N815
    pilotsStatus: ctypes.Array[ctypes.c_int8]  # noqa: N815
    bumpIntensity: float  # noqa: N815
    latitude: float
    longitude: float
    RTT_size: ctypes.Array[ctypes.c_uint16]
    RTT_area: ctypes.Array[ctypes.Array[ctypes.c_uint16]]
    iffBackupMode1Digit1: bytes  # noqa: N815
    iffBackupMode1Digit2: bytes  # noqa: N815
    iffBackupMode3ADigit1: bytes  # noqa: N815
    iffBackupMode3ADigit2: bytes  # noqa: N815
    instrLight: int  # noqa: N815
    bettyBits: int  # noqa: N815
    miscBits: int  # noqa: N815
    RALT: float

    _fields_ = (
        ("nozzlePos2", ctypes.c_float),
        ("rpm2", ctypes.c_float),
        ("ftit2", ctypes.c_float),
        ("oilPressure2", ctypes.c_float),
        ("navMode", ctypes.c_uint8),
        ("AAUZ", ctypes.c_float),
        ("tacanInfo", ctypes.c_char * 2),
        ("AltCalReading", ctypes.c_int32),
        ("altBits", ctypes.c_uint32),
        ("powerBits", ctypes.c_uint32),
        ("blinkBits", ctypes.c_uint32),
        ("cmdsMode", ctypes.c_int32),
        ("uhf_panel_preset", ctypes.c_int32),
        ("uhf_panel_frequency", ctypes.c_int32),
        ("cabinAlt", ctypes.c_float),
        ("hydPressureA", ctypes.c_float),
        ("hydPressureB", ctypes.c_float),
        ("currentTime", ctypes.c_int32),
        ("vehicleACD", ctypes.c_int16),
        ("VersionNum", ctypes.c_int32),
        ("fuelFlow2", ctypes.c_float),
        ("RwrInfo", ctypes.c_char * _RWRINFO_SIZE),
        ("lefPos", ctypes.c_float),
        ("tefPos", ctypes.c_float),
        ("vtolPos", ctypes.c_float),
        ("pilotsOnline", ctypes.c_uint8),
        ("pilotsCallsign", (ctypes.c_char * _CALLSIGN_LEN) * _MAX_CALLSIGNS),
        ("pilotsStatus", ctypes.c_int8 * _MAX_CALLSIGNS),
        ("bumpIntensity", ctypes.c_float),
        ("latitude", ctypes.c_float),
        ("longitude", ctypes.c_float),
        ("RTT_size", ctypes.c_uint16 * 2),
        ("RTT_area", (ctypes.c_uint16 * 4) * _RTT_NO_OF_AREAS),
        ("iffBackupMode1Digit1", ctypes.c_char),
        ("iffBackupMode1Digit2", ctypes.c_char),
        ("iffBackupMode3ADigit1", ctypes.c_char),
        ("iffBackupMode3ADigit2", ctypes.c_char),
        ("instrLight", ctypes.c_uint8),
        ("bettyBits", ctypes.c_uint32),
        ("miscBits", ctypes.c_uint32),
        ("RALT", ctypes.c_float),
    )


class BmsIntellivibeData(ctypes.Structure):
    """MSVC-aligned FalconIntellivibeSharedMemoryArea layout (52 bytes, IVibeData.h)."""

    AAMissileFired: int
    AGMissileFired: int
    BombDropped: int
    FlareDropped: int
    ChaffDropped: int
    BulletsFired: int
    CollisionCounter: int
    IsFiringGun: bool
    IsEndFlight: bool
    IsEjecting: bool
    In3D: bool
    IsPaused: bool
    IsFrozen: bool
    IsOverG: bool
    IsOnGround: bool
    IsExitGame: bool
    Gforce: float
    eyex: float
    eyey: float
    eyez: float
    lastdamage: int
    damageforce: float
    whendamage: int

    _fields_ = (
        ("AAMissileFired", ctypes.c_uint8),
        ("AGMissileFired", ctypes.c_uint8),
        ("BombDropped", ctypes.c_uint8),
        ("FlareDropped", ctypes.c_uint8),
        ("ChaffDropped", ctypes.c_uint8),
        ("BulletsFired", ctypes.c_uint8),
        ("CollisionCounter", ctypes.c_int32),
        ("IsFiringGun", ctypes.c_bool),
        ("IsEndFlight", ctypes.c_bool),
        ("IsEjecting", ctypes.c_bool),
        ("In3D", ctypes.c_bool),
        ("IsPaused", ctypes.c_bool),
        ("IsFrozen", ctypes.c_bool),
        ("IsOverG", ctypes.c_bool),
        ("IsOnGround", ctypes.c_bool),
        ("IsExitGame", ctypes.c_bool),
        ("Gforce", ctypes.c_float),
        ("eyex", ctypes.c_float),
        ("eyey", ctypes.c_float),
        ("eyez", ctypes.c_float),
        ("lastdamage", ctypes.c_int32),
        ("damageforce", ctypes.c_float),
        ("whendamage", ctypes.c_uint32),
    )


def _finite_float(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def _nonneg_int(value: float) -> int | None:
    if not math.isfinite(value) or value < 0.0:
        return None
    return round(value)


def _clean_ded_line(raw: bytes) -> str:
    body = raw.split(b"\x00", 1)[0]
    chars: list[str] = []
    for byte in body:
        if byte in _DED_GLYPH_MAP:
            chars.append(_DED_GLYPH_MAP[byte])
        elif 0x20 <= byte <= 0x7E:
            chars.append(chr(byte))
        else:
            chars.append(" ")
    return " ".join("".join(chars).split())


def _rwr_symbol_label(symbol: int, idx: int) -> str:
    if symbol in _BMS_RWR_SYMBOLS:
        return _BMS_RWR_SYMBOLS[symbol]
    if symbol > 0:
        return f"Radar #{symbol}"
    return f"Emitter {idx + 1}"


def _extract_fd2_notes(fd2: BmsFlightData2) -> list[str]:
    notes: list[str] = []
    if fd2.navMode in NAV_MODE_LABELS:
        notes.append(f"HSI {NAV_MODE_LABELS[fd2.navMode]}")
    if fd2.cmdsMode in CMDS_MODE_LABELS:
        notes.append(f"CMDS {CMDS_MODE_LABELS[fd2.cmdsMode]}")
    return notes


def _extract_ded_notes(fd: BmsFlightData, fd2: BmsFlightData2 | None) -> tuple[str, ...]:
    notes: list[str] = []
    if fd.lightBits & LIGHTBIT_MASTER_CAUTION:
        notes.append("MASTER CAUTION")
    if fd.lightBits2 & LIGHTBIT2_LAUNCH:
        notes.append("RWR MISSILE LAUNCH")
    if fd.lightBits & LIGHTBIT_ECM:
        notes.append("ECM XMIT")
    if fd2 is None or not (fd2.miscBits & MISCBIT_RALT_VALID):
        baro_z = _finite_float(fd.z)
        if baro_z is not None and -baro_z >= 100.0:
            notes.append(f"ALT {round(-baro_z)} ft MSL")
    stpt_dist = _finite_float(fd.distanceToBeacon)
    stpt_brg = _finite_float(fd.bearingToBeacon)
    if stpt_dist is not None and stpt_dist > 0.0 and stpt_brg is not None:
        notes.append(f"STPT brg {round(stpt_brg) % 360:03d} {stpt_dist:.1f} NM")
    if fd2 is not None:
        notes.extend(_extract_fd2_notes(fd2))
    for row in fd.DEDLines:
        cleaned = _clean_ded_line(bytes(row))
        if cleaned:
            notes.append(cleaned)
    return tuple(notes)


def _format_bms_vector(  # noqa: PLR0913 - compact shared vector builder for RWR and STPT
    label: str,
    kind: str,
    bearing_deg: float,
    own_hdg: float,
    session: str,
    *,
    range_nm: float | None = None,
    kias: float | None = None,
) -> dict[str, object]:
    brg = round(bearing_deg) % 360
    delta = round((bearing_deg - own_hdg + 540.0) % 360.0 - 180.0)
    tdir = "on nose" if abs(delta) < 8 else ("right" if delta > 0 else "left")
    clk = (round(delta / 30.0) % 12) or 12
    turn_txt = "dead ahead" if tdir == "on nose" else f"turn {tdir} {abs(delta)} deg"
    out: dict[str, object] = {
        "found": True,
        "in_3d": True,
        "session": session,
        "label": label,
        "kind": kind,
        "bearing_deg": brg,
        "turn_deg": delta,
        "turn_dir": tdir,
        "clock": clk,
    }
    if range_nm is not None:
        eta = round((range_nm / kias) * 60.0, 1) if (kias is not None and kias >= 40.0) else None
        eta_txt = f", ETA {eta:.1f} min" if eta is not None else ""
        out["range_nm"] = range_nm
        out["eta_min"] = eta
        out["summary"] = f"{label}: heading {brg:03d} ({turn_txt}), {range_nm:.1f} NM{eta_txt}."
    else:
        out["summary"] = f"Priority RWR emitter: heading {brg:03d} ({turn_txt}, {clk} o'clock)."
    return out


def format_rwr_picture(fd: BmsFlightData, heading_deg: float | None = None) -> str:
    """Format active Falcon BMS RWR emitters with decoded symbols into clock/bearing brevity."""
    count = max(0, min(int(fd.RwrObjectCount), MAX_RWR_OBJECTS))
    if count <= 0:
        return "RWR clear: no emitters detected."
    items: list[str] = []
    for idx in range(count):
        raw_bearing = float(fd.bearing[idx])
        if not math.isfinite(raw_bearing):
            continue
        brg = math.degrees(raw_bearing) % 360.0
        rel = ((brg - heading_deg + 540.0) % 360.0) - 180.0 if heading_deg is not None else brg
        clk = (round(rel / 30.0) % 12) or 12
        tag = (
            "LAUNCH" if fd.missileLaunch[idx] else ("LOCK" if fd.missileActivity[idx] else "SEARCH")
        )
        sym = _rwr_symbol_label(int(fd.RWRsymbol[idx]), idx)
        items.append(f"{sym} ({tag}): {clk} o'clock (brg {round(brg) % 360:03d})")
    return "; ".join(items[:6]) if items else "RWR clear: no valid emitter bearings."


def _extract_threat(fd: BmsFlightData, chaff: int | None, flare: int | None) -> ThreatState:
    count = max(0, min(int(fd.RwrObjectCount), MAX_RWR_OBJECTS))
    any_launch = False
    any_lock = False
    best_priority: tuple[int, int, int, float] | None = None
    best_bearing: float | None = None
    for idx in range(count):
        is_launch = bool(fd.missileLaunch[idx])
        is_lock = bool(fd.missileActivity[idx])
        any_launch = any_launch or is_launch
        any_lock = any_lock or is_lock
        raw_bearing = float(fd.bearing[idx])
        if not math.isfinite(raw_bearing):
            continue
        raw_lethality = float(fd.lethality[idx])
        lethality = raw_lethality if math.isfinite(raw_lethality) else 0.0
        priority = (
            1 if is_launch else 0,
            1 if is_lock else 0,
            1 if fd.selected[idx] else 0,
            lethality,
        )
        if best_priority is None or priority > best_priority:
            best_priority = priority
            best_bearing = math.degrees(raw_bearing) % 360.0
    missile_launch = bool(fd.lightBits2 & LIGHTBIT2_LAUNCH) or any_launch
    radar_lock = missile_launch or any_lock
    return ThreatState(
        radar_lock=radar_lock,
        missile_launch=missile_launch,
        bearing_deg=best_bearing,
        bearing_frame="compass",
        emitters=count,
        chaff_count=chaff,
        flare_count=flare,
    )


def _resolve_heading(fd: BmsFlightData) -> float | None:
    hdg = _finite_float(fd.currentHeading)
    if hdg is not None and hdg != 0.0:
        return hdg % 360.0
    yaw = _finite_float(fd.yaw)
    if yaw is not None and yaw != 0.0:
        return math.degrees(yaw) % 360.0
    if hdg is not None:
        return 0.0
    return None


def _resolve_altitude_agl_ft(fd2: BmsFlightData2 | None) -> float | None:
    if fd2 is None or not (fd2.miscBits & MISCBIT_RALT_VALID):
        return None
    ralt = _finite_float(fd2.RALT)
    return abs(ralt) if ralt is not None else None


def parse_shared_memory_bytes(
    fd_bytes: bytes,
    fd2_bytes: bytes | None = None,
    iv_bytes: bytes | None = None,
) -> tuple[FlightContext, ThreatState]:
    """Parse raw Falcon BMS shared-memory buffers into normalized FlightContext + ThreatState."""
    if len(fd_bytes) < ctypes.sizeof(BmsFlightData):
        raise ValueError(
            f"FalconSharedMemoryArea buffer too small: {len(fd_bytes)} < "
            f"{ctypes.sizeof(BmsFlightData)}"
        )
    fd = BmsFlightData.from_buffer_copy(fd_bytes)
    fd2 = (
        BmsFlightData2.from_buffer_copy(fd2_bytes)
        if fd2_bytes is not None and len(fd2_bytes) >= ctypes.sizeof(BmsFlightData2)
        else None
    )
    iv = (
        BmsIntellivibeData.from_buffer_copy(iv_bytes)
        if iv_bytes is not None and len(iv_bytes) >= ctypes.sizeof(BmsIntellivibeData)
        else None
    )

    ias_kt = _finite_float(fd.kias)
    altitude_agl_ft = _resolve_altitude_agl_ft(fd2)
    heading_deg = _resolve_heading(fd)
    gear_val = _finite_float(fd.gearPos)
    gear_down = None if gear_val is None else gear_val > 0.5
    sb_val = _finite_float(fd.speedBrake)
    speedbrake_out = (
        True
        if (fd.lightBits3 & LIGHTBIT3_SPEEDBRAKE)
        else (None if sb_val is None else sb_val > 0.1)
    )

    on_ground = (
        bool(fd.lightBits & LIGHTBIT_ONGROUND)
        or bool(fd.lightBits3 & LIGHTBIT3_ONGROUND)
        or (iv is not None and bool(iv.IsOnGround))
    )
    exited_or_2d = iv is not None and (not iv.In3D or iv.IsExitGame or iv.IsEndFlight)
    airborne = (
        not on_ground
        and not exited_or_2d
        and (
            (altitude_agl_ft is not None and altitude_agl_ft >= 15.0)
            or (ias_kt is not None and ias_kt >= 70.0 and gear_down is False)
        )
    )
    in_3d = (not exited_or_2d) if iv is not None else bool(fd.hsiBits & HSIBIT_FLYING)
    paused = True if iv is None else bool(iv.IsPaused or iv.IsFrozen)
    multiplayer = True if fd2 is None else fd2.pilotsOnline > 1
    chaff = _nonneg_int(fd.ChaffCount)
    flare = _nonneg_int(fd.FlareCount)

    aircraft = (
        _BMS_AIRCRAFT_BY_ACD.get(fd2.vehicleACD, "F-16C_50") if fd2 is not None else "F-16C_50"
    )
    ctx = FlightContext(
        sim="bms",
        aircraft=aircraft,
        session="bms-3d" if in_3d else "",
        airborne=airborne,
        paused=paused,
        multiplayer=multiplayer,
        ias_kt=ias_kt,
        altitude_agl_ft=altitude_agl_ft,
        heading_deg=heading_deg,
        gear_down=gear_down,
        speedbrake_out=speedbrake_out,
        aoa_deg=_finite_float(fd.alpha),
        mach=_finite_float(fd.mach),
        g_load=_finite_float(iv.Gforce) if iv is not None else None,
        rpm_pct=_finite_float(fd.rpm),
        fuel_internal=_finite_float(fd.internalFuel),
        chaff=chaff,
        flare=flare,
        cockpit_notes=_extract_ded_notes(fd, fd2),
    )
    return ctx, _extract_threat(fd, chaff, flare)


def _format_single_key(dik: int, mod_mask: int) -> str:
    parts = [label for bit, _, label in _MODIFIER_SPECS if mod_mask & bit]
    parts.append(DIK_NAMES.get(dik, f"DIK_0x{dik:02X}"))
    return "+".join(parts)


def format_combo_label(dik: int, mod_mask: int, combo_dik: int = 0, combo_mod: int = 0) -> str:
    """Format a Falcon BMS DirectInput key + optional combo prefix into a readable label."""
    main = _format_single_key(dik, mod_mask)
    if 0 < combo_dik < _UNBOUND_DIK:
        return f"{_format_single_key(combo_dik, combo_mod)}, {main}"
    return main


def parse_keyfile_text(text: str) -> dict[str, BmsKeyBinding]:
    """Parse Falcon BMS .key file text into callback -> BmsKeyBinding (keyboard bindings only)."""
    bindings: dict[str, BmsKeyBinding] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _KEYFILE_LINE_RE.match(line)
        if match is None:
            continue
        callback, _, _, dik_s, mod_s, combo_dik_s, combo_mod_s, _, description = match.groups()
        if callback == "SimDoNothing":
            continue
        dik = int(dik_s, 0)
        if dik <= 0 or dik == _UNBOUND_DIK:
            continue
        mod_mask = int(mod_s)
        raw_combo_dik = int(combo_dik_s, 0)
        if 0 < raw_combo_dik < _UNBOUND_DIK:
            combo_dik = raw_combo_dik
            combo_mod = int(combo_mod_s)
        else:
            combo_dik = 0
            combo_mod = 0
        if callback not in bindings:
            bindings[callback] = BmsKeyBinding(
                callback=callback,
                dik=dik,
                mod_mask=mod_mask,
                combo_dik=combo_dik,
                combo_mod=combo_mod,
                description=description.strip(),
                combo_label=format_combo_label(dik, mod_mask, combo_dik, combo_mod),
            )
    return bindings


def _active_keyfile_from_pop(config_dir: Path) -> Path | None:
    if not config_dir.is_dir():
        return None
    key_files = sorted(
        (p for p in config_dir.glob("*.key") if p.is_file()),
        key=lambda p: len(p.stem),
        reverse=True,
    )
    if not key_files:
        return None
    pop_files = sorted(
        (p for p in config_dir.glob("*.pop") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for pop_path in pop_files:
        try:
            raw = pop_path.read_bytes()
        except OSError:
            continue
        for key_path in key_files:
            stem_bytes = key_path.stem.encode("ascii", errors="ignore")
            if stem_bytes and re.search(
                rb"(?<![A-Za-z0-9_-])" + re.escape(stem_bytes) + rb"\x00", raw, re.IGNORECASE
            ):
                return key_path
    return None


def load_keybindings(bms_root: Path) -> dict[str, BmsKeyBinding]:
    """Load the active Falcon BMS keyfile from pilot .pop config, or merge standard defaults."""
    config_dir = bms_root / "User" / "Config"
    active = _active_keyfile_from_pop(config_dir)
    if active is not None:
        return parse_keyfile_text(active.read_text(encoding="utf-8", errors="replace"))
    merged: dict[str, BmsKeyBinding] = {}
    for filename in reversed(_KEYFILE_NAMES):
        key_path = config_dir / filename
        if key_path.is_file():
            merged.update(
                parse_keyfile_text(key_path.read_text(encoding="utf-8", errors="replace"))
            )
    return merged


def _stroke_events(dik: int, mod_mask: int) -> list[tuple[int, bool, bool]]:
    mods = [scancode for bit, scancode, _ in _MODIFIER_SPECS if mod_mask & bit]
    scancode = dik & 0x7F
    extended = dik >= 0x80
    events: list[tuple[int, bool, bool]] = [(mod_sc, False, False) for mod_sc in mods]
    events.append((scancode, extended, False))
    events.append((scancode, extended, True))
    events.extend((mod_sc, False, True) for mod_sc in reversed(mods))
    return events


def format_send_input_events(binding: BmsKeyBinding) -> list[tuple[int, bool, bool]]:
    """Build deterministic (scancode, extended, keyup) SendInput sequence for a BMS binding."""
    events: list[tuple[int, bool, bool]] = []
    if 0 < binding.combo_dik < _UNBOUND_DIK:
        events.extend(_stroke_events(binding.combo_dik, binding.combo_mod))
    if 0 < binding.dik < _UNBOUND_DIK:
        events.extend(_stroke_events(binding.dik, binding.mod_mask))
    return events


def read_shared_memory_win32(
    name: str, size: int
) -> bytes | None:  # pragma: no cover - live Win32 shared memory OS boundary
    """Read `size` bytes from an open Win32 named shared memory mapping, or None if absent."""
    data: bytes | None = None
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenFileMappingW.argtypes = (ctypes.c_uint32, ctypes.c_int32, ctypes.c_wchar_p)
        kernel32.OpenFileMappingW.restype = ctypes.c_void_p
        kernel32.MapViewOfFile.argtypes = (
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_size_t,
        )
        kernel32.MapViewOfFile.restype = ctypes.c_void_p
        kernel32.UnmapViewOfFile.argtypes = (ctypes.c_void_p,)
        kernel32.UnmapViewOfFile.restype = ctypes.c_int32
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_int32

        file_map_read = 0x0004
        handle = kernel32.OpenFileMappingW(file_map_read, 0, name)
        if handle:
            try:
                view = kernel32.MapViewOfFile(handle, file_map_read, 0, 0, size)
                if view:
                    try:
                        data = ctypes.string_at(view, size)
                    finally:
                        kernel32.UnmapViewOfFile(view)
            finally:
                kernel32.CloseHandle(handle)
    return data


def _dispatch_key_events(
    events: Sequence[tuple[int, bool, bool]],
    emit: Callable[[int, bool, bool], None],
    *,
    hold_s: float = 0.03,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Emit key events while tracking pressed modifiers so finally always releases them."""
    _win32_input.dispatch_key_events(events, emit, _MODIFIER_SCANCODES, hold_s=hold_s, sleep=sleep)


def is_bms_foreground_win32() -> bool:
    """Return True iff the current Win32 foreground window belongs to Falcon BMS.exe."""
    return _win32_input.is_foreground_process(_BMS_PROCESS_NAME)


def send_key_events(
    events: Sequence[tuple[int, bool, bool]],
    hold_s: float = 0.03,
) -> None:
    """Dispatch DirectInput-compatible scan codes via Win32 SendInput when BMS is focused."""
    _win32_input.send_scancode_events(
        _BMS_PROCESS_NAME,
        events,
        _MODIFIER_SCANCODES,
        hold_s=hold_s,
        is_foreground=lambda _name: is_bms_foreground_win32(),
    )


def _is_bms_install(path: Path) -> bool:
    return path.is_dir() and (path / _BMS_INSTALL_MARKER).is_dir()


def _is_blocked_control(callback: str, description: str = "") -> bool:
    return (
        callback.lower() in _BLOCKED_CALLBACKS
        or bool(_BLOCKED_CALLBACK_RE.search(callback))
        or bool(is_destructive_request(callback, description))
    )


_CALLBACK_HINTS: dict[str, str] = {
    "SimSelectSRMOverride": "Weapons Dogfight Guns Cannon EEGS Select Override",
    "SimSelectMRMOverride": "Weapons BVR AMRAAM Missile Select Override",
    "SimDeselectOverride": "Weapons Cancel Deselect Dogfight MRM Override",
    "SimTMSUp": "Sensors Radar Target Lock Acquire STT Bore ACM Point Track",
    "SimTMSDown": "Sensors Radar Break Lock Unlock Deselect Clear Cancel Vertical Scan",
    "SimTMSLeft": "Sensors Radar TGP Polarity WHOT BHOT IFF",
    "SimTMSRight": "Sensors Radar ACM 30x20 HUD Scan TGP Area Track",
    "SimRadarRangeStepUp": "Sensors Radar Range Increase Scale Up",
    "SimRadarRangeStepDown": "Sensors Radar Range Decrease Scale Down",
    "SimRadarBarScanChange": "Sensors Radar Bar Scan Azimuth Bars",
    "SimRadarAzimuthScanChange": "Sensors Radar Azimuth Scan Width",
    "SimArmMasterArm": "Weapons Master Arm On Hot Armed",
    "SimSafeMasterArm": "Weapons Master Arm Safe Off",
    "AWACSRequestPicture": "AWACS Radio Picture Hostiles Bandits Scan",
    "AWACSVectorToThreat": "AWACS Radio Bogey Dope Vector Nearest Threat Hostile",
    "AWACSDeclare": "AWACS Radio Declare Contact IFF",
    "SimDMSUp": "Sensors Display Management HUD SOI",
    "SimDMSDown": "Sensors Display Management Swap MFD SOI TGP HAD",
    "SimRightHptPower": "Sensors Targeting Pod TGP Litening Sniper Right Hardpoint Power",
    "SimLeftHptPower": "Sensors SEAD HTS HARM Pod Left Hardpoint Power",
    "SimLaserArmToggle": "Sensors TGP Laser Arm Designator Toggle",
    "SimTriggerFirstDetent": "Sensors TGP Laser Fire Lase First Detent",
    "SimTriggerSecondDetent": "Weapons Gun Trigger Fire Cannon Second Detent",
    "SimPickle": "Weapons Release Bomb Missile LGB JDAM Maverick HARM Pickle Rifle Magnum",
    "SimPinkySwitch": "Sensors TGP HARM Expand FOV Zoom",
    "SimToggleMissileCage": "Weapons Maverick Sidewinder Uncage Slave",
    "SimMissileStep": "Weapons Missile Step HARM HAS POS HAD",
    "SimICPAG": "Master Mode Air to Ground AG A/G Strike",
    "SimICPAA": "Master Mode Air to Air AA A/A Combat",
    "SimICPNav": "Master Mode Navigation Nav Steerpoint",
    "SimFCRPower": "Sensors Fire Control Radar FCR Power",
    "AFBrakesOut": "Flight Controls Airbrake Speedbrake Boards Open Extend",
    "AFBrakesIn": "Flight Controls Airbrake Speedbrake Boards Close Retract",
    "AFBrakesToggle": "Flight Controls Airbrake Speedbrake Boards Toggle",
    "AFGearToggle": "Landing Gear Handle Up Down Toggle",
    "SimFuelDoorToggle": "Air Refuel AAR Door Slipway Open Close",
    "SimCATSwitch": "Stores Config CAT I CAT III Switch",
    "SimMainPowerInc": "Electrical Main Power Battery Switch",
    "SimDropFlare": "Countermeasures Drop Dispense Flares IR",
    "SimDropChaff": "Countermeasures Drop Dispense Chaff Radar",
    "SimSlapSwitch": "Countermeasures Emergency Dispense Chaff Flares",
    "SimCMSUp": "Countermeasures Program Dispense Chaff Flares",
    "SimStepMasterArm": "Weapons Master Arm Hot Safe",
}


def _binding_to_entry(binding: BmsKeyBinding, *, allow_destructive: bool = False) -> ControlEntry:
    label = binding.description or binding.callback
    base_cat = label.split(":", 1)[0].strip() if ":" in label else "BMS"
    hint = _CALLBACK_HINTS.get(binding.callback, "")
    category = f"{base_cat} {hint}".strip() if hint else base_cat
    blocked = not allow_destructive and _is_blocked_control(binding.callback, binding.description)
    return ControlEntry(
        control_id=f"bms:{binding.callback}",
        aircraft="F-16C_50",
        source="bms_keyfile",
        identifier=binding.callback,
        interface="keybind",
        label=label,
        category=category,
        bindings=(binding.combo_label,) if binding.combo_label else (),
        unavailable=(
            "guarded action blocked (repeat call required, or switch Guard: Eager in Settings)"
            if blocked
            else ""
        ),
    )


def _cms_candidates(action: CmsActionKind, threat: ThreatState) -> tuple[str, ...]:
    if action == "chaff":
        return ("SimCMSUp", "SimDropChaff", "SimSlapSwitch")
    if action == "flare":
        return (
            ("SimDropFlare", "SimSlapSwitch", "SimCMSUp")
            if threat.ir_threat
            else ("SimSlapSwitch", "SimDropFlare", "SimCMSUp")
        )
    return (
        ("SimSlapSwitch", "SimCMSUp", "SimDropChaff", "SimDropFlare")
        if threat.missile_launch
        else ("SimCMSUp", "SimSlapSwitch", "SimDropChaff", "SimDropFlare")
    )


class BmsSimPlugin:
    """Optional Falcon BMS 4.38 adapter implementing the SimPlugin protocol."""

    sim_id: SimId = "bms"
    display_name: str = "Falcon BMS 4.38"

    def __init__(
        self,
        install_dir: Path | None = None,
        *,
        search_dirs: Sequence[Path] | None = None,
        reader: ShmReader | None = None,
        sender: KeySender | None = None,
    ) -> None:
        self._install_dir = install_dir
        self._search_dirs: tuple[Path, ...] | None = (
            tuple(search_dirs) if search_dirs is not None else None
        )
        self._reader: ShmReader = reader if reader is not None else read_shared_memory_win32
        self._sender: KeySender = sender if sender is not None else send_key_events
        self._lock = threading.Lock()
        self._bindings_cache: dict[str, BmsKeyBinding] | None = None
        self._in_3d: bool = False
        self._session_seq: int = 0
        self._last_sim_time: int | None = None

    def _reset_session(self) -> None:
        with self._lock:
            self._in_3d = False
            self._last_sim_time = None

    def detect_install(self) -> Path | None:
        """Return the active Falcon BMS installation root if found on disk."""
        if self._install_dir is not None and _is_bms_install(self._install_dir):
            return self._install_dir
        return discover_sim_install("bms", search_dirs=self._search_dirs)

    def is_running(self) -> bool:
        """Return True when Falcon BMS shared memory is open and the game has not exited."""
        fd_bytes = self._reader(SHM_FLIGHT_DATA, ctypes.sizeof(BmsFlightData))
        if fd_bytes is None or len(fd_bytes) < ctypes.sizeof(BmsFlightData):
            return False
        iv_bytes = self._reader(SHM_INTELLIVIBE, ctypes.sizeof(BmsIntellivibeData))
        if iv_bytes is not None and len(iv_bytes) >= ctypes.sizeof(BmsIntellivibeData):
            iv = BmsIntellivibeData.from_buffer_copy(iv_bytes)
            if iv.IsExitGame:
                return False
        return True

    def read_state(self) -> tuple[FlightContext, ThreatState] | None:
        """Read live Falcon BMS telemetry + RWR threats, or None if not in active 3D flight."""
        fd_bytes = self._reader(SHM_FLIGHT_DATA, ctypes.sizeof(BmsFlightData))
        if fd_bytes is None or len(fd_bytes) < ctypes.sizeof(BmsFlightData):
            self._reset_session()
            return None
        fd2_bytes = self._reader(SHM_FLIGHT_DATA2, ctypes.sizeof(BmsFlightData2))
        iv_bytes = self._reader(SHM_INTELLIVIBE, ctypes.sizeof(BmsIntellivibeData))
        if iv_bytes is not None and len(iv_bytes) >= ctypes.sizeof(BmsIntellivibeData):
            iv = BmsIntellivibeData.from_buffer_copy(iv_bytes)
            if iv.IsExitGame or iv.IsEndFlight or not iv.In3D:
                self._reset_session()
                return None
        else:
            fd = BmsFlightData.from_buffer_copy(fd_bytes)
            if not (fd.hsiBits & HSIBIT_FLYING):
                self._reset_session()
                return None
        ctx, threat = parse_shared_memory_bytes(fd_bytes, fd2_bytes, iv_bytes)
        sim_time = (
            BmsFlightData2.from_buffer_copy(fd2_bytes).currentTime
            if fd2_bytes is not None and len(fd2_bytes) >= ctypes.sizeof(BmsFlightData2)
            else None
        )
        with self._lock:
            time_dropped = (
                sim_time is not None
                and self._last_sim_time is not None
                and sim_time < self._last_sim_time
            )
            if not self._in_3d or time_dropped:
                self._session_seq += 1
            self._in_3d = True
            self._last_sim_time = sim_time
            seq = self._session_seq
        return ctx.model_copy(update={"session": f"bms-3d-{seq}"}), threat

    def _read_3d_flight_data(self) -> BmsFlightData | None:
        fd_bytes = self._reader(SHM_FLIGHT_DATA, ctypes.sizeof(BmsFlightData))
        if fd_bytes is None or len(fd_bytes) < ctypes.sizeof(BmsFlightData):
            return None
        iv_bytes = self._reader(SHM_INTELLIVIBE, ctypes.sizeof(BmsIntellivibeData))
        if iv_bytes is not None and len(iv_bytes) >= ctypes.sizeof(BmsIntellivibeData):
            iv = BmsIntellivibeData.from_buffer_copy(iv_bytes)
            if iv.IsExitGame or iv.IsEndFlight or not iv.In3D:
                return None
            return BmsFlightData.from_buffer_copy(fd_bytes)
        fd = BmsFlightData.from_buffer_copy(fd_bytes)
        return fd if (fd.hsiBits & HSIBIT_FLYING) else None

    def rwr_picture(self) -> str:
        """Return a concise clock/bearing RWR emitter picture from live BMS 3D shared memory."""
        fd = self._read_3d_flight_data()
        return "" if fd is None else format_rwr_picture(fd, _resolve_heading(fd))

    def rwr_count(self) -> int:
        """Return the active live BMS 3D RWR emitter count (0 when not in 3D or clear)."""
        fd = self._read_3d_flight_data()
        if fd is None:
            return 0
        count = max(0, min(int(fd.RwrObjectCount), MAX_RWR_OBJECTS))
        return sum(1 for idx in range(count) if math.isfinite(float(fd.bearing[idx])))

    def active_vector(self, target: str = "") -> dict[str, object]:
        """Compute instant heading, turn, range, and ETA for active BMS STPT or RWR emitter."""
        fd = self._read_3d_flight_data()
        if fd is None:
            return {
                "found": False,
                "in_3d": False,
                "target": target,
                "summary": "Falcon BMS is not in 3D flight.",
            }
        hdg = _resolve_heading(fd)
        own_hdg = hdg if hdg is not None else 0.0
        sess = f"bms-3d-{self._session_seq or 1}"
        q = " ".join(target.strip().lower().split())
        want_rwr = any(k in q for k in ("bandit", "threat", "rwr", "bogey", "hostile", "enemy"))
        if want_rwr:
            threat = _extract_threat(fd, None, None)
            if threat.bearing_deg is not None:
                return _format_bms_vector(
                    "Priority RWR Emitter", "rwr", threat.bearing_deg, own_hdg, sess
                )
            return {
                "found": False,
                "in_3d": True,
                "session": sess,
                "target": target,
                "summary": "No active BMS RWR emitter bearing available.",
            }
        generic_stpt = {
            "",
            "stpt",
            "steerpoint",
            "active steerpoint",
            "next steerpoint",
            "waypoint",
            "wp",
            "sp",
            "nav",
            "home",
            "base",
            "divert",
            "beacon",
            "active",
        }
        if q not in generic_stpt:
            return {
                "found": False,
                "in_3d": True,
                "session": sess,
                "target": target,
                "summary": (
                    f"Falcon BMS shared memory exposes only the currently active steerpoint, "
                    f"not {target!r}. Select it on the ICP/DED first."
                ),
            }
        stpt_dist = _finite_float(fd.distanceToBeacon)
        stpt_brg = _finite_float(fd.bearingToBeacon)
        if stpt_dist is not None and stpt_dist > 0.0 and stpt_brg is not None:
            return _format_bms_vector(
                "Active Steerpoint",
                "steerpoint",
                stpt_brg % 360.0,
                own_hdg,
                sess,
                range_nm=round(stpt_dist, 1),
                kias=_finite_float(fd.kias),
            )
        return {
            "found": False,
            "in_3d": True,
            "session": sess,
            "target": target,
            "summary": "No active BMS steerpoint bearing available.",
        }

    def awacs_macro(self, kind: Literal["bogey_dope", "picture"] = "bogey_dope") -> str:
        """Issue a Falcon BMS AWACS call via direct keybinding or 2-step Q-menu macro."""
        self._guard_not_multiplayer()
        all_bindings = self.bindings()
        direct = "AWACSVectorToThreat" if kind == "bogey_dope" else "AWACSRequestPicture"
        if direct in all_bindings:
            return self.execute_control(direct)
        menu = all_bindings.get("RadioAWACSCommand")
        events: list[tuple[int, bool, bool]] = (
            format_send_input_events(menu) if menu is not None else _stroke_events(0x10, 0)
        )
        digit_dik = 0x03 if kind == "bogey_dope" else 0x02  # '2' = Bogey Dope, '1' = Picture
        events.extend(_stroke_events(digit_dik, 0))
        self._sender(events)
        label = "Bogey Dope (Q -> 2)" if kind == "bogey_dope" else "Picture (Q -> 1)"
        return f"Sent BMS AWACS macro: {label}."

    def _guard_not_multiplayer(self) -> None:
        guard_singleplayer_unpaused(self.read_state(), "Falcon BMS")

    def bindings(self) -> dict[str, BmsKeyBinding]:
        """Return cached BMS keyboard bindings loaded from the detected installation."""
        with self._lock:
            cached = self._bindings_cache
        if cached is not None:
            return cached
        root = self.detect_install()
        loaded = load_keybindings(root) if root is not None else {}
        with self._lock:
            self._bindings_cache = loaded
        return loaded

    def list_controls(
        self, query: str = "", limit: int = 25, *, allow_destructive: bool = False
    ) -> list[ControlEntry]:
        """Search BMS keyboard controls ranked by callback and control_index."""
        entries = [
            _binding_to_entry(binding, allow_destructive=allow_destructive)
            for binding in self.bindings().values()
        ]
        q_cb = strip_sim_prefix(query.strip(), "bms").lower()
        if q_cb:
            cb_hits = [e for e in entries if e.identifier.lower() == q_cb]
            if cb_hits:
                return cb_hits[:limit]
        return search_entries(entries, query, limit=limit)

    def _find_binding(self, name: str) -> BmsKeyBinding | None:
        all_bindings = self.bindings()
        if name in all_bindings:
            return all_bindings[name]
        low = name.lower()
        for callback, binding in all_bindings.items():
            if callback.lower() == low or binding.description.lower() == low:
                return binding
        return None

    def execute_control(self, name: str, *, allow_destructive: bool = False) -> str:
        """Dispatch a Falcon BMS control keybinding; block destructive controls unless allowed."""
        key = strip_sim_prefix(name, "bms")
        binding = self._find_binding(key)
        callback = binding.callback if binding is not None else key
        description = binding.description if binding is not None else ""
        g_label = f"{description} ({callback})" if description else callback
        if not allow_destructive and (
            _is_blocked_control(callback, description)
            or evaluate_repeat_guard("", g_label)[0] != "none"
        ):
            raise ValueError(f"Blocked destructive BMS control: {key}")
        self._guard_not_multiplayer()
        if binding is None:
            raise ValueError(f"Unknown or unbound BMS control: {key}")
        self._sender(format_send_input_events(binding))
        return f"Sent BMS control {binding.callback} ({binding.combo_label})."

    def dispense_cms(self, action: CmsActionKind, threat: ThreatState) -> str:
        """Select and dispatch an appropriate Falcon BMS countermeasure binding for `action`."""
        if action == "none":
            return "No BMS countermeasures dispensed."
        self._guard_not_multiplayer()
        all_bindings = self.bindings()
        for callback in _cms_candidates(action, threat):
            if callback in all_bindings:
                return self.execute_control(callback)
        raise ValueError(f"No bound BMS countermeasure control available for {action!r}.")
