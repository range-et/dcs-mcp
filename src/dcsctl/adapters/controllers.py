# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only WinMM controller diagnostics, with explicit identity/API limitations."""

import ctypes as ct
import math
import sys
import time
from typing import Any

from pydantic import Field

from dcsctl.core.errors import InvalidInputError, IoError, UnsupportedPlatformError
from dcsctl.core.models import AxisRecording, StrictModel

AXES = ("x", "y", "z", "r", "u", "v")
UINT = ct.c_uint32


class JoyCaps(ct.Structure):
    _fields_ = [
        ("mid", ct.c_uint16),
        ("pid", ct.c_uint16),
        ("name", ct.c_wchar * 32),
        *[
            (n, UINT)
            for n in (
                "xmin",
                "xmax",
                "ymin",
                "ymax",
                "zmin",
                "zmax",
                "buttons",
                "periodmin",
                "periodmax",
                "rmin",
                "rmax",
                "umin",
                "umax",
                "vmin",
                "vmax",
                "caps",
                "maxaxes",
                "axes",
                "maxbuttons",
            )
        ],
        ("regkey", ct.c_wchar * 32),
        ("oem", ct.c_wchar * 260),
    ]


class JoyPosition(ct.Structure):
    _fields_ = [
        (name, UINT)
        for name in (
            "size",
            "flags",
            *AXES,
            "buttons",
            "buttonnumber",
            "pov",
            "reserved1",
            "reserved2",
        )
    ]


class Controller(StrictModel):
    id: str
    slot: int = Field(ge=0)
    name: str
    vendor_id: int
    product_id: int
    connected: bool
    axes: tuple[str, ...]
    buttons: int
    has_pov: bool
    ranges: dict[str, tuple[int, int]]
    identity: str = (
        "slot is session-local; vendor/product/name do not distinguish identical devices"
    )
    backend: str = "winmm"
    limitation: str = "up to 6 axes/32 buttons; not raw sensor data; DCS GUID mapping unverified"


def _api() -> Any:
    if sys.platform != "win32":
        raise UnsupportedPlatformError("Controller diagnostics require Windows.")
    else:
        api = getattr(ct, "WinDLL")("winmm")  # noqa: B009 - absent on non-Windows hosts
        api.joyGetDevCapsW.argtypes = [ct.c_size_t, ct.POINTER(JoyCaps), UINT]
        api.joyGetPosEx.argtypes = [UINT, ct.POINTER(JoyPosition)]
        api.joyGetNumDevs.restype = UINT
        return api


def _name(caps: JoyCaps) -> str:
    if sys.platform == "win32":
        import winreg  # noqa: PLC0415

        path = (
            r"System\CurrentControlSet\Control\MediaProperties\PrivateProperties\Joystick\OEM"
            f"\\VID_{caps.mid:04X}&PID_{caps.pid:04X}"
        )
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return str(winreg.QueryValueEx(key, "OEMName")[0])
        except OSError:
            pass
    return str(caps.name)


def enumerate_controllers() -> tuple[Controller, ...]:
    api = _api()
    result: list[Controller] = []
    for slot in range(min(int(api.joyGetNumDevs()), 256)):
        caps = JoyCaps()
        if api.joyGetDevCapsW(slot, ct.byref(caps), ct.sizeof(caps)) != 0:
            continue
        axes = (
            "x",
            "y",
            *(axis for axis, flag in zip(AXES[2:], (1, 2, 4, 8), strict=True) if caps.caps & flag),
        )
        pos = JoyPosition()
        pos.size, pos.flags = ct.sizeof(pos), 255
        connected = api.joyGetPosEx(slot, ct.byref(pos)) == 0
        result.append(
            Controller(
                id=f"winmm:{caps.mid:04x}:{caps.pid:04x}:{slot}",
                slot=slot,
                name=_name(caps),
                vendor_id=int(caps.mid),
                product_id=int(caps.pid),
                connected=connected,
                axes=axes,
                buttons=int(caps.buttons),
                has_pov=bool(caps.caps & 16),
                ranges={
                    a: (int(getattr(caps, a + "min")), int(getattr(caps, a + "max"))) for a in axes
                },
            )
        )
    return tuple(result)


def positions(slot: int) -> dict[str, int]:
    if not 0 <= slot < 256:
        raise InvalidInputError("Invalid controller slot.")
    api = _api()
    pos = JoyPosition()
    pos.size, pos.flags = ct.sizeof(pos), 255
    code = api.joyGetPosEx(slot, ct.byref(pos))
    if code:
        raise IoError(f"Controller slot {slot} unavailable (WinMM {code}).")
    return {name: int(getattr(pos, name)) for name in (*AXES, "buttons", "pov")}


def sample(device: str, axis: str, seconds: float, phase: str) -> AxisRecording:
    if not math.isfinite(seconds) or not 0 < seconds <= 60 or phase not in ("rest", "sweep"):
        raise InvalidInputError("Sample duration must be in (0,60] seconds; phase rest or sweep.")
    controller = next((c for c in enumerate_controllers() if c.id == device and c.connected), None)
    if controller is None or axis not in controller.axes:
        raise InvalidInputError("Connected controller/axis not found; enumerate devices again.")
    values: list[int] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and len(values) < 6000:
        values.append(positions(controller.slot)[axis])
        time.sleep(min(0.01, max(0, deadline - time.monotonic())))
    if not values:
        raise IoError("No controller samples captured.")
    lo, hi = controller.ranges[axis]
    return AxisRecording(
        schema_version=1,
        device=controller.name,
        axis=axis,
        logical_min=lo,
        logical_max=hi,
        self_centering=phase == "rest",
        sweep=tuple(values),
        rest=tuple(values) if phase == "rest" else (),
    )
