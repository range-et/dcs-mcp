# SPDX-License-Identifier: GPL-3.0-or-later
"""60 Hz loopback UDP camera receiver and 2D TrackIR magnetic head-aim cursor controller."""

from __future__ import annotations

import contextlib
import ctypes
import json
import math
import socket
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from dcsctl.adapters.cockpit_geometry import CockpitGeometryMap
from dcsctl.adapters.controllers import positions as winmm_positions
from dcsctl.core.errors import IoError, UnsupportedPlatformError
from dcsctl.core.gaze import (
    CameraPose,
    OneEuroFilterState,
    SwitchGazeTarget,
    is_inside_cockpit,
    one_euro_step,
    pick_gazed_switch,
    project_to_screen,
    ray_angle_deg,
    world_to_cockpit_local,
)
from dcsctl.core.models import StrictModel
from dcsctl.sims._win32_input import is_foreground_process

DEFAULT_CAMERA_UDP_PORT = 17960
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_UDP_BYTES = 4096
_REQUIRED_CAM_KEYS = ("px", "py", "pz", "xx", "xy", "xz", "yx", "yy", "yz", "zx", "zy", "zz")

_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_CURSOR_SHOWING = 0x00000001
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

MouseButton = Literal["left", "right"]
PovDir = Literal["up", "right", "down", "left"]
HeadAimMode = Literal["off", "active", "free_aim", "yielded", "paused"]

_U32, _I32, _VP, _SZ = ctypes.c_uint32, ctypes.c_int32, ctypes.c_void_p, ctypes.c_size_t


class _Point(ctypes.Structure):
    _fields_ = (("x", _I32), ("y", _I32))


class _Rect(ctypes.Structure):
    _fields_ = (("left", _I32), ("top", _I32), ("right", _I32), ("bottom", _I32))


class _CursorInfo(ctypes.Structure):
    _fields_ = (
        ("cb_size", _U32),
        ("flags", _U32),
        ("h_cursor", _VP),
        ("pt_screen_pos", _Point),
    )


class _MouseInput(ctypes.Structure):
    _fields_ = (
        ("dx", _I32),
        ("dy", _I32),
        ("mouse_data", _U32),
        ("dw_flags", _U32),
        ("time", _U32),
        ("dw_extra_info", _SZ),
    )


class _KeybdInput(ctypes.Structure):
    _fields_ = (
        ("w_vk", ctypes.c_uint16),
        ("w_scan", ctypes.c_uint16),
        ("dw_flags", _U32),
        ("time", _U32),
        ("dw_extra_info", _SZ),
    )


class _HardwareInput(ctypes.Structure):
    _fields_ = (
        ("u_msg", _U32),
        ("w_param_l", ctypes.c_uint16),
        ("w_param_h", ctypes.c_uint16),
    )


class _InputUnion(ctypes.Union):
    _fields_ = (("mi", _MouseInput), ("ki", _KeybdInput), ("hi", _HardwareInput))


class _Input(ctypes.Structure):
    _fields_ = (("type", _U32), ("union", _InputUnion))


def _coerce_finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float, str)):
        return None
    try:
        out = float(val)
    except ValueError:
        return None
    return out if math.isfinite(out) else None


def _coerce_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes"}
    return False


def _parse_pipe_fields(stripped: str) -> dict[str, Any] | None:
    if "|" not in stripped or "=" not in stripped:
        return None
    fields: dict[str, Any] = {}
    for token in stripped.split("|"):
        if "=" not in token:
            return None
        key, raw_val = token.split("=", 1)
        clean_key = key.strip()
        if not clean_key:
            return None
        fields[clean_key] = raw_val.strip()
    return fields


def _extract_raw_fields(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if not stripped:
        return None
    if stripped.startswith("{"):
        try:
            loaded: Any = json.loads(stripped)
        except ValueError:
            return None
        return loaded if isinstance(loaded, dict) else None
    return _parse_pipe_fields(stripped)


def _lookup_alias(fields: dict[str, Any], primary: str, alias: str) -> Any:
    if primary in fields:
        return fields[primary]
    return fields.get(alias)


def _optional_float(
    fields: dict[str, Any], primary: str, alias: str, default: float
) -> float | None:
    raw = _lookup_alias(fields, primary, alias)
    if raw is None or (isinstance(raw, str) and raw.lower() in {"", "null", "none"}):
        return default
    return _coerce_finite_float(raw)


def _decode_packet_text(raw: bytes | str) -> str | None:
    if not raw or len(raw) > _MAX_UDP_BYTES:
        return None
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _parse_optional_fov(fields: dict[str, Any]) -> tuple[bool, float | None]:
    raw_fov = _lookup_alias(fields, "fov_deg", "fov")
    if raw_fov is None or (isinstance(raw_fov, str) and raw_fov.lower() in {"", "null", "none"}):
        return (True, None)
    cand_fov = _coerce_finite_float(raw_fov)
    if cand_fov is None:
        return (False, None)
    return (True, cand_fov if 0.0 < cand_fov < 180.0 else None)


def _extract_cam_and_opt(
    fields: dict[str, Any],
) -> tuple[dict[str, float], dict[str, float]] | None:
    cam: dict[str, float] = {}
    for key in _REQUIRED_CAM_KEYS:
        val = _coerce_finite_float(fields.get(key))
        if val is None:
            return None
        cam[key] = val
    opt_specs = (
        ("self_x", "sx", 0.0),
        ("self_y", "sy", 0.0),
        ("self_z", "sz", 0.0),
        ("heading_rad", "hdg", 0.0),
        ("pitch_rad", "pitch", 0.0),
        ("bank_rad", "bank", 0.0),
        ("timestamp_s", "t", 0.0),
    )
    opt: dict[str, float] = {}
    for long_k, short_k, default in opt_specs:
        parsed = _optional_float(fields, long_k, short_k, default)
        if parsed is None:
            return None
        opt[long_k] = parsed
    return (cam, opt)


def parse_camera_packet(raw: bytes | str) -> CameraPose | None:
    """Parse a loopback UDP JSON or pipe-delimited camera pose packet into ``CameraPose``."""
    text = _decode_packet_text(raw)
    if text is None:
        return None
    fields = _extract_raw_fields(text)
    if fields is None:
        return None
    extracted = _extract_cam_and_opt(fields)
    if extracted is None:
        return None
    cam, opt = extracted
    fov_ok, fov_deg = _parse_optional_fov(fields)
    if not fov_ok:
        return None
    raw_phase = fields.get("phase", "simulation")
    phase = raw_phase if isinstance(raw_phase, str) and raw_phase else "simulation"
    raw_menu = _lookup_alias(fields, "menu_open", "menu")
    return CameraPose(
        px=cam["px"],
        py=cam["py"],
        pz=cam["pz"],
        xx=cam["xx"],
        xy=cam["xy"],
        xz=cam["xz"],
        yx=cam["yx"],
        yy=cam["yy"],
        yz=cam["yz"],
        zx=cam["zx"],
        zy=cam["zy"],
        zz=cam["zz"],
        self_x=opt["self_x"],
        self_y=opt["self_y"],
        self_z=opt["self_z"],
        heading_rad=opt["heading_rad"],
        pitch_rad=opt["pitch_rad"],
        bank_rad=opt["bank_rad"],
        timestamp_s=opt["timestamp_s"],
        phase=phase,
        menu_open=_coerce_bool(raw_menu),
        fov_deg=fov_deg,
    )


class CameraUdpListener:
    """Non-blocking loopback-only UDP receiver for 60 Hz camera pose packets."""

    def __init__(
        self,
        port: int = DEFAULT_CAMERA_UDP_PORT,
        *,
        host: str = "127.0.0.1",
        sock_factory: Callable[[int, int], Any] | None = None,
    ) -> None:
        if host not in _LOOPBACK_HOSTS:
            raise ValueError(f"CameraUdpListener must bind to loopback only, got {host!r}.")
        if not 0 <= port <= 65535:
            raise ValueError(f"UDP port out of range: {port}")
        self._host = host
        self._port = port
        self._sock_factory = socket.socket if sock_factory is None else sock_factory
        self._sock: Any = None
        self.bound_port: int | None = None
        self.latest_pose: CameraPose | None = None
        self.packets_received: int = 0
        self.packets_dropped: int = 0

    def start(self) -> int:
        if self._sock is not None and self.bound_port is not None:
            return self.bound_port
        family = socket.AF_INET6 if self._host == "::1" else socket.AF_INET
        sock = self._sock_factory(family, socket.SOCK_DGRAM)
        try:
            sock.setblocking(False)
            sock.bind((self._host, self._port))
            self.bound_port = int(sock.getsockname()[1])
            self._sock = sock
            return self.bound_port
        except OSError:
            with contextlib.suppress(OSError):
                sock.close()
            raise

    def poll_latest(self) -> CameraPose | None:
        if self._sock is None:
            return None
        newest: CameraPose | None = None
        while True:
            try:
                data, _addr = self._sock.recvfrom(_MAX_UDP_BYTES)
            except OSError:
                break
            pose = parse_camera_packet(data)
            if pose is None:
                self.packets_dropped += 1
            else:
                self.packets_received += 1
                newest = pose
                self.latest_pose = pose
        return newest

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        self.bound_port = None
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()

    def __enter__(self) -> CameraUdpListener:
        self.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class HotasButtonSpec(StrictModel):
    """HOTAS digital button or 4-way POV hat binding on a WinMM joystick slot."""

    slot: int
    button_index: int | None = None
    pov_dir: PovDir | None = None


class HotasZoomAxisSpec(StrictModel):
    """HOTAS analog axis binding used to modulate DCS camera hFOV."""

    slot: int
    axis: Literal["x", "y", "z", "r", "u", "v"] = "z"
    raw_min: int = 0
    raw_max: int = 65535
    inverted: bool = False


class HotasBindings(StrictModel):
    """User HOTAS bindings for head-aim ergonomics."""

    helmet_aim: HotasButtonSpec | None = None
    free_aim: HotasButtonSpec | None = None
    left_click: HotasButtonSpec | None = None
    right_click: HotasButtonSpec | None = None
    wheel_up: HotasButtonSpec | None = None
    wheel_down: HotasButtonSpec | None = None
    zoom_axis: HotasZoomAxisSpec | None = None


class HotasState(StrictModel):
    """Instantaneous sampled state of head-aim HOTAS controls."""

    helmet_aim: bool = False
    free_aim: bool = False
    left_click: bool = False
    right_click: bool = False
    wheel_up: bool = False
    wheel_down: bool = False
    zoom_norm: float | None = None


def _pov_matches(pov_val: int, direction: PovDir) -> bool:
    if pov_val < 0 or pov_val >= 36000:
        return False
    if direction == "up":
        return pov_val <= 4500 or pov_val >= 31500
    if direction == "right":
        return 4500 < pov_val <= 13500
    if direction == "down":
        return 13500 < pov_val <= 22500
    return 22500 < pov_val < 31500


def _eval_button(spec: HotasButtonSpec | None, slot_data: dict[int, dict[str, int]]) -> bool:
    if spec is None:
        return False
    pos = slot_data.get(spec.slot)
    if pos is None:
        return False
    if spec.button_index is not None and spec.button_index >= 0:
        return bool(pos.get("buttons", 0) & (1 << spec.button_index))
    if spec.pov_dir is not None:
        return _pov_matches(pos.get("pov", 65535), spec.pov_dir)
    return False


def _eval_zoom(
    spec: HotasZoomAxisSpec | None, slot_data: dict[int, dict[str, int]]
) -> float | None:
    if spec is None or spec.raw_max <= spec.raw_min:
        return None
    pos = slot_data.get(spec.slot)
    if pos is None or spec.axis not in pos:
        return None
    norm = (pos[spec.axis] - spec.raw_min) / float(spec.raw_max - spec.raw_min)
    clamped = max(0.0, min(1.0, norm))
    return 1.0 - clamped if spec.inverted else clamped


def poll_winmm_hotas(
    bindings: HotasBindings,
    *,
    read_slot: Callable[[int], dict[str, int]] | None = None,
) -> HotasState:
    """Poll configured WinMM joystick slots once and return current ``HotasState``."""
    reader = winmm_positions if read_slot is None else read_slot
    specs: tuple[HotasButtonSpec | HotasZoomAxisSpec | None, ...] = (
        bindings.helmet_aim,
        bindings.free_aim,
        bindings.left_click,
        bindings.right_click,
        bindings.wheel_up,
        bindings.wheel_down,
        bindings.zoom_axis,
    )
    slots = {spec.slot for spec in specs if spec is not None}
    slot_data: dict[int, dict[str, int]] = {}
    for slot in slots:
        try:
            slot_data[slot] = reader(slot)
        except (IoError, OSError, UnsupportedPlatformError):
            continue
    return HotasState(
        helmet_aim=_eval_button(bindings.helmet_aim, slot_data),
        free_aim=_eval_button(bindings.free_aim, slot_data),
        left_click=_eval_button(bindings.left_click, slot_data),
        right_click=_eval_button(bindings.right_click, slot_data),
        wheel_up=_eval_button(bindings.wheel_up, slot_data),
        wheel_down=_eval_button(bindings.wheel_down, slot_data),
        zoom_norm=_eval_zoom(bindings.zoom_axis, slot_data),
    )


def normalize_virtual_desktop_coords(  # noqa: PLR0913, PLR0917
    x: int,
    y: int,
    virt_left: int,
    virt_top: int,
    virt_width: int,
    virt_height: int,
) -> tuple[int, int]:
    """Normalize virtual-screen pixel coordinates into Win32 SendInput ``[0, 65535]`` units."""
    w = max(1, virt_width - 1)
    h = max(1, virt_height - 1)
    nx = round(((x - virt_left) * 65535.0) / w)
    ny = round(((y - virt_top) * 65535.0) / h)
    return (max(0, min(65535, nx)), max(0, min(65535, ny)))


def _load_user32(user32: Any | None = None) -> Any | None:
    if user32 is not None:
        return user32
    if sys.platform != "win32":
        return None
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is None:
        return None
    dll = win_dll("user32", use_last_error=True)
    dll.GetCursorPos.argtypes = (ctypes.POINTER(_Point),)
    dll.GetCursorPos.restype = _I32
    dll.GetCursorInfo.argtypes = (ctypes.POINTER(_CursorInfo),)
    dll.GetCursorInfo.restype = _I32
    dll.GetSystemMetrics.argtypes = (_I32,)
    dll.GetSystemMetrics.restype = _I32
    dll.SendInput.argtypes = (_U32, ctypes.POINTER(_Input), _I32)
    dll.SendInput.restype = _U32
    dll.GetForegroundWindow.argtypes = ()
    dll.GetForegroundWindow.restype = _VP
    dll.GetClientRect.argtypes = (_VP, ctypes.POINTER(_Rect))
    dll.GetClientRect.restype = _I32
    dll.ClientToScreen.argtypes = (_VP, ctypes.POINTER(_Point))
    dll.ClientToScreen.restype = _I32
    return dll


def win32_get_cursor_pos(*, user32: Any | None = None) -> tuple[int, int] | None:
    """Return current Windows virtual-screen cursor coordinates, or ``None`` if unavailable."""
    dll = _load_user32(user32)
    if dll is None:
        return None
    pt = _Point()
    if not dll.GetCursorPos(ctypes.byref(pt)):
        return None
    return (int(pt.x), int(pt.y))


def win32_is_cursor_visible(*, user32: Any | None = None) -> bool:
    """Check ``GetCursorInfo().flags & CURSOR_SHOWING`` without toggling DCS cursor mode."""
    dll = _load_user32(user32)
    if dll is None:
        return False
    info = _CursorInfo(cb_size=ctypes.sizeof(_CursorInfo))
    if not dll.GetCursorInfo(ctypes.byref(info)):
        return False
    return bool(info.flags & _CURSOR_SHOWING)


def _send_mouse_input(dll: Any, mi: _MouseInput) -> None:
    inp = _Input(type=_INPUT_MOUSE, union=_InputUnion(mi=mi))
    dll.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_Input))


def win32_send_mouse_move(x: int, y: int, *, user32: Any | None = None) -> None:
    """Move cursor to virtual desktop pixel ``(x, y)`` via Win32 ``SendInput``."""
    dll = _load_user32(user32)
    if dll is None:
        return
    v_left = int(dll.GetSystemMetrics(_SM_XVIRTUALSCREEN))
    v_top = int(dll.GetSystemMetrics(_SM_YVIRTUALSCREEN))
    v_w = int(dll.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
    v_h = int(dll.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
    nx, ny = normalize_virtual_desktop_coords(x, y, v_left, v_top, v_w, v_h)
    flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
    _send_mouse_input(dll, _MouseInput(dx=nx, dy=ny, dw_flags=flags))


def win32_send_mouse_button(
    button: MouseButton,
    pressed: bool,
    *,
    user32: Any | None = None,
) -> None:
    """Emit a synthetic Win32 left/right mouse button press or release."""
    dll = _load_user32(user32)
    if dll is None:
        return
    if button == "left":
        flag = _MOUSEEVENTF_LEFTDOWN if pressed else _MOUSEEVENTF_LEFTUP
    else:
        flag = _MOUSEEVENTF_RIGHTDOWN if pressed else _MOUSEEVENTF_RIGHTUP
    _send_mouse_input(dll, _MouseInput(dw_flags=flag))


def win32_send_mouse_wheel(delta: int, *, user32: Any | None = None) -> None:
    """Emit a synthetic Win32 mouse wheel tick (typically ``+120`` or ``-120``)."""
    dll = _load_user32(user32)
    if dll is None or delta == 0:
        return
    _send_mouse_input(dll, _MouseInput(mouse_data=delta & 0xFFFFFFFF, dw_flags=_MOUSEEVENTF_WHEEL))


def win32_get_dcs_client_rect(
    *,
    user32: Any | None = None,
    is_dcs_foreground: Callable[[str], bool] | None = None,
) -> tuple[int, int, int, int] | None:
    """Return ``(left, top, width, height)`` of foreground ``DCS.exe`` client area, or ``None``."""
    fg = is_foreground_process if is_dcs_foreground is None else is_dcs_foreground
    dll = _load_user32(user32) if fg("DCS.exe") else None
    hwnd = dll.GetForegroundWindow() if dll is not None else None
    if dll is None or not hwnd:
        return None
    rect = _Rect()
    if not dll.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    width = int(rect.right - rect.left)
    height = int(rect.bottom - rect.top)
    origin = _Point(x=0, y=0)
    if width <= 0 or height <= 0 or not dll.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    return (int(origin.x), int(origin.y), width, height)


@dataclass(frozen=True)
class CursorPlatform:
    """Injectable OS/HOTAS callbacks enabling deterministic 100% unit-test coverage."""

    get_cursor_pos: Callable[[], tuple[int, int] | None]
    send_mouse_move: Callable[[int, int], None]
    send_mouse_button: Callable[[MouseButton, bool], None]
    send_mouse_wheel: Callable[[int], None]
    get_dcs_client_rect: Callable[[], tuple[int, int, int, int] | None]
    is_cursor_visible: Callable[[], bool]
    poll_hotas: Callable[[], HotasState]
    clock: Callable[[], float] = time.monotonic


def make_win32_platform(
    bindings: HotasBindings | None = None,
    *,
    user32: Any | None = None,
    read_slot: Callable[[int], dict[str, int]] | None = None,
    is_dcs_foreground: Callable[[str], bool] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> CursorPlatform:
    """Construct a production ``CursorPlatform`` backed by Win32 SendInput + WinMM HOTAS."""
    active_bindings = HotasBindings() if bindings is None else bindings
    return CursorPlatform(
        get_cursor_pos=lambda: win32_get_cursor_pos(user32=user32),
        send_mouse_move=lambda x, y: win32_send_mouse_move(x, y, user32=user32),
        send_mouse_button=lambda btn, down: win32_send_mouse_button(btn, down, user32=user32),
        send_mouse_wheel=lambda delta: win32_send_mouse_wheel(delta, user32=user32),
        get_dcs_client_rect=lambda: win32_get_dcs_client_rect(
            user32=user32, is_dcs_foreground=is_dcs_foreground
        ),
        is_cursor_visible=lambda: win32_is_cursor_visible(user32=user32),
        poll_hotas=lambda: poll_winmm_hotas(active_bindings, read_slot=read_slot),
        clock=clock,
    )


class HeadAimConfig(StrictModel):
    """Tuning parameters for 2D TrackIR magnetic snapping, hysteresis, and mouse yield."""

    enabled_on_start: bool = False
    momentary_hold_s: float = 0.4
    mouse_yield_px: float = 6.0
    mouse_yield_idle_s: float = 2.5
    mouse_resume_head_deg: float = 4.0
    acquire_deg: float = 3.0
    release_deg: float = 4.5
    switch_margin_deg: float = 0.8
    gesture_break_deg: float = 12.0
    inside_cockpit_max_m: float = 5.0
    wheel_repeat_initial_s: float = 0.30
    wheel_repeat_interval_s: float = 0.12
    wheel_step_delta: int = 120
    min_cutoff_hz: float = 1.2
    beta: float = 0.04
    d_cutoff_hz: float = 1.0
    tracking_timeout_s: float = 0.5
    auto_off_no_snap_s: float = 15.0


class HeadAimSnapshot(StrictModel):
    """Result of one head-aim controller tick for HUD overlays, voice Q&A, and tests."""

    mode: HeadAimMode
    snapped: SwitchGazeTarget | None = None
    passive_gaze: SwitchGazeTarget | None = None
    gesture_locked: bool = False
    cursor_screen_xy: tuple[int, int] | None = None
    effective_hfov_deg: float = 75.0
    inside_cockpit: bool = False


def _unit_vec(v: tuple[float, float, float]) -> tuple[float, float, float]:
    mag = math.hypot(v[0], v[1], v[2])
    if mag <= 1e-12:
        return (1.0, 0.0, 0.0)
    return (v[0] / mag, v[1] / mag, v[2] / mag)


def _geometry_to_targets(geom: CockpitGeometryMap) -> tuple[SwitchGazeTarget, ...]:
    return tuple(
        SwitchGazeTarget(
            connector=sw.connector,
            device_id=sw.device_id,
            command_id=sw.command_id,
            hint=sw.hint,
            kind=sw.kind,
            cx=sw.cx,
            cy=sw.cy,
            cz=sw.cz,
        )
        for sw in geom.switches
    )


class HeadAimCursorController:
    """2D TrackIR magnetic cockpit cursor with 1-Euro filtering, gesture lock, and auto-yield."""

    def __init__(
        self,
        platform: CursorPlatform,
        *,
        geometry: CockpitGeometryMap | None = None,
        config: HeadAimConfig | None = None,
    ) -> None:
        self._platform = platform
        self._config = HeadAimConfig() if config is None else config
        self._geometry: CockpitGeometryMap | None = None
        self._targets: tuple[SwitchGazeTarget, ...] = ()
        self._fov_override_deg: float | None = None
        self._effective_hfov_deg: float = 75.0
        self._aim_enabled: bool = self._config.enabled_on_start
        self._yielded: bool = False
        self._prev_aim_btn: bool = False
        self._aim_press_t: float = 0.0
        self._aim_was_active: bool = False
        self._aim_was_yielded: bool = False
        self._left_held: bool = False
        self._right_held: bool = False
        self._left_latched_off: bool = False
        self._right_latched_off: bool = False
        self._wheel_dir: int = 0
        self._wheel_next_t: float = 0.0
        self._wheel_latched_off: bool = False
        self._snapped_connector: str = ""
        self._last_written_cursor: tuple[int, int] | None = None
        self._mouse_last_pos: tuple[int, int] | None = None
        self._mouse_last_move_t: float = 0.0
        self._yield_gaze_dir: tuple[float, float, float] = (1.0, 0.0, 0.0)
        self._last_step_t: float | None = None
        self._last_pose_t: float | None = None
        self._no_snap_since_t: float | None = None
        self._eye_filters: list[OneEuroFilterState] = [OneEuroFilterState() for _ in range(3)]
        self._dir_filters: list[OneEuroFilterState] = [OneEuroFilterState() for _ in range(3)]
        if geometry is not None:
            self.set_geometry(geometry)

    @property
    def geometry(self) -> CockpitGeometryMap | None:
        return self._geometry

    @property
    def effective_hfov_deg(self) -> float:
        return self._effective_hfov_deg

    def set_geometry(self, geometry: CockpitGeometryMap | None) -> None:
        self.release_all()
        self._geometry = geometry
        self._targets = () if geometry is None else _geometry_to_targets(geometry)
        self._effective_hfov_deg = 75.0 if geometry is None else geometry.default_fov_deg
        self._fov_override_deg = None
        self._snapped_connector = ""
        self._last_written_cursor = None
        self._eye_filters = [OneEuroFilterState() for _ in range(3)]
        self._dir_filters = [OneEuroFilterState() for _ in range(3)]

    def set_fov_override(self, fov_deg: float) -> None:
        if 0.0 < fov_deg < 180.0:
            self._fov_override_deg = fov_deg
            self._effective_hfov_deg = fov_deg

    def reset_fov(self) -> None:
        """Reset manual FOV override back to aircraft default FOV."""
        self._fov_override_deg = None
        self._effective_hfov_deg = (
            75.0 if self._geometry is None else self._geometry.default_fov_deg
        )

    def _resolve_hfov(self, pose: CameraPose, zoom_norm: float | None) -> float:
        if pose.fov_deg is not None and 0.0 < pose.fov_deg < 180.0:
            return pose.fov_deg
        if zoom_norm is not None and self._geometry is not None:
            lo, hi = self._geometry.fov_limits
            clamped = max(0.0, min(1.0, zoom_norm))
            return lo + clamped * (hi - lo)
        if self._fov_override_deg is not None:
            return self._fov_override_deg
        return 75.0 if self._geometry is None else self._geometry.default_fov_deg

    def release_all(self, *, latch_buttons: bool = False) -> None:
        """Immediately release any held synthetic mouse clicks and cancel scroll repeat."""
        if self._left_held:
            self._platform.send_mouse_button("left", False)
            self._left_held = False
        if self._right_held:
            self._platform.send_mouse_button("right", False)
            self._right_held = False
        self._wheel_dir = 0
        if latch_buttons:
            self._left_latched_off = True
            self._right_latched_off = True
            self._wheel_latched_off = True

    def close(self) -> None:
        self.release_all()
        self._aim_enabled = False
        self._yielded = False
        self._snapped_connector = ""
        self._last_written_cursor = None

    def _update_helmet_aim_button(self, pressed: bool, now: float) -> None:
        if pressed and not self._prev_aim_btn:
            self._aim_press_t = now
            self._aim_was_active = self._aim_enabled
            self._aim_was_yielded = self._yielded
            self._aim_enabled = True
            self._yielded = False
            self._last_written_cursor = None
            self._no_snap_since_t = None
        elif not pressed and self._prev_aim_btn:
            held_s = now - self._aim_press_t
            should_turn_off = held_s >= self._config.momentary_hold_s or (
                self._aim_was_active and not self._aim_was_yielded
            )
            if should_turn_off:
                self._aim_enabled = False
                self.release_all(latch_buttons=True)
        self._prev_aim_btn = pressed

    def _smooth_eye_and_dir(
        self,
        cpt_eye: tuple[float, float, float],
        local_fwd: tuple[float, float, float],
        dt: float,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        cfg = self._config
        eye_out: list[float] = []
        dir_out: list[float] = []
        for idx in range(3):
            e_val, self._eye_filters[idx] = one_euro_step(
                self._eye_filters[idx],
                cpt_eye[idx],
                dt,
                cfg.min_cutoff_hz,
                cfg.beta,
                cfg.d_cutoff_hz,
            )
            d_val, self._dir_filters[idx] = one_euro_step(
                self._dir_filters[idx],
                local_fwd[idx],
                dt,
                cfg.min_cutoff_hz,
                cfg.beta,
                cfg.d_cutoff_hz,
            )
            eye_out.append(e_val)
            dir_out.append(d_val)
        return (
            (eye_out[0], eye_out[1], eye_out[2]),
            _unit_vec((dir_out[0], dir_out[1], dir_out[2])),
        )

    def _update_mouse_yield(self, gaze_dir: tuple[float, float, float], now: float) -> None:
        if not self._aim_enabled:
            return
        cur = self._platform.get_cursor_pos()
        if cur is None:
            return
        if not self._yielded:
            if self._last_written_cursor is None:
                return
            dist_px = math.hypot(
                cur[0] - self._last_written_cursor[0], cur[1] - self._last_written_cursor[1]
            )
            if dist_px > self._config.mouse_yield_px:
                self._yielded = True
                self._mouse_last_pos = cur
                self._mouse_last_move_t = now
                self._yield_gaze_dir = gaze_dir
                self._last_written_cursor = None
                self.release_all(latch_buttons=True)
            return
        if (
            self._mouse_last_pos is None
            or math.hypot(cur[0] - self._mouse_last_pos[0], cur[1] - self._mouse_last_pos[1]) > 2.0
        ):
            self._mouse_last_pos = cur
            self._mouse_last_move_t = now
        idle_s = now - self._mouse_last_move_t
        head_deg = ray_angle_deg((0.0, 0.0, 0.0), self._yield_gaze_dir, gaze_dir)
        if (
            idle_s >= self._config.mouse_yield_idle_s
            and head_deg > self._config.mouse_resume_head_deg
        ):
            self._yielded = False
            self._last_written_cursor = None

    def _clear_released_latches(self, hotas: HotasState) -> None:
        if not hotas.left_click:
            self._left_latched_off = False
        if not hotas.right_click:
            self._right_latched_off = False
        if not hotas.wheel_up and not hotas.wheel_down:
            self._wheel_latched_off = False

    def _update_click_actions(self, hotas: HotasState, now: float) -> None:
        visible = self._platform.is_cursor_visible()
        want_left = hotas.left_click and not self._left_latched_off
        want_right = hotas.right_click and not self._right_latched_off
        if want_left and not self._left_held and visible:
            self._platform.send_mouse_button("left", True)
            self._left_held = True
        elif not want_left and self._left_held:
            self._platform.send_mouse_button("left", False)
            self._left_held = False
        if want_right and not self._right_held and visible:
            self._platform.send_mouse_button("right", True)
            self._right_held = True
        elif not want_right and self._right_held:
            self._platform.send_mouse_button("right", False)
            self._right_held = False
        self._update_wheel_actions(hotas, visible, now)

    def _update_wheel_actions(self, hotas: HotasState, visible: bool, now: float) -> None:
        if self._wheel_latched_off or not visible or (hotas.wheel_up == hotas.wheel_down):
            self._wheel_dir = 0
            return
        desired = 1 if hotas.wheel_up else -1
        if desired != self._wheel_dir:
            self._wheel_dir = desired
            self._platform.send_mouse_wheel(desired * self._config.wheel_step_delta)
            self._wheel_next_t = now + self._config.wheel_repeat_initial_s
        elif now >= self._wheel_next_t:
            self._platform.send_mouse_wheel(desired * self._config.wheel_step_delta)
            self._wheel_next_t = now + self._config.wheel_repeat_interval_s

    def _check_auto_off(self, has_snap: bool, gesture_active: bool, now: float) -> bool:
        limit = self._config.auto_off_no_snap_s
        if limit <= 0.0 or has_snap or gesture_active:
            self._no_snap_since_t = None
            return False
        if self._no_snap_since_t is None:
            self._no_snap_since_t = now
            return False
        if now - self._no_snap_since_t >= limit:
            self._aim_enabled = False
            self._no_snap_since_t = None
            self.release_all(latch_buttons=True)
            return True
        return False

    def step(self, pose: CameraPose | None) -> HeadAimSnapshot:
        """Advance head-aim smoothing, snapping, mouse yield, and HOTAS actions by one tick."""
        now = self._platform.clock()
        dt = 0.0 if self._last_step_t is None else max(0.0, now - self._last_step_t)
        self._last_step_t = now
        hotas = self._platform.poll_hotas()
        self._clear_released_latches(hotas)
        self._update_helmet_aim_button(hotas.helmet_aim, now)
        if pose is None:
            if (
                self._last_pose_t is None
                or (now - self._last_pose_t) > self._config.tracking_timeout_s
            ):
                self.release_all(latch_buttons=True)
                self._snapped_connector = ""
            return HeadAimSnapshot(
                mode="off" if not self._aim_enabled else "paused",
                effective_hfov_deg=self._effective_hfov_deg,
            )
        self._last_pose_t = now
        self._effective_hfov_deg = self._resolve_hfov(pose, hotas.zoom_norm)
        geom = self._geometry
        if geom is None or pose.phase != "simulation" or pose.menu_open:
            self.release_all(latch_buttons=True)
            self._snapped_connector = ""
            return HeadAimSnapshot(
                mode="off" if not self._aim_enabled else "paused",
                effective_hfov_deg=self._effective_hfov_deg,
            )
        inside = is_inside_cockpit(pose, geom.cockpit_eye_xyz, self._config.inside_cockpit_max_m)
        if not inside:
            self.release_all(latch_buttons=True)
            self._snapped_connector = ""
            return HeadAimSnapshot(
                mode="off" if not self._aim_enabled else "paused",
                effective_hfov_deg=self._effective_hfov_deg,
                inside_cockpit=False,
            )
        return self._step_in_cockpit(pose, geom, hotas, dt, now)

    def _step_in_cockpit(
        self,
        pose: CameraPose,
        geom: CockpitGeometryMap,
        hotas: HotasState,
        dt: float,
        now: float,
    ) -> HeadAimSnapshot:
        local_eye, local_fwd, local_up, local_right = world_to_cockpit_local(pose)
        raw_cpt_eye = (
            local_eye[0] - geom.cockpit_eye_xyz[0],
            local_eye[1] - geom.cockpit_eye_xyz[1],
            local_eye[2] - geom.cockpit_eye_xyz[2],
        )
        sm_eye, sm_fwd = self._smooth_eye_and_dir(raw_cpt_eye, local_fwd, dt)
        cfg = self._config
        passive = pick_gazed_switch(
            sm_eye,
            sm_fwd,
            self._targets,
            acquire_deg=cfg.acquire_deg,
            release_deg=cfg.release_deg,
            switch_margin_deg=cfg.switch_margin_deg,
        )
        self._update_mouse_yield(sm_fwd, now)
        rect = self._platform.get_dcs_client_rect()
        if not self._aim_enabled:
            self.release_all()
            self._snapped_connector = ""
            return HeadAimSnapshot(
                mode="off",
                passive_gaze=passive,
                effective_hfov_deg=self._effective_hfov_deg,
                inside_cockpit=True,
            )
        if rect is None:
            self.release_all(latch_buttons=True)
            self._snapped_connector = ""
            return HeadAimSnapshot(
                mode="paused",
                passive_gaze=passive,
                effective_hfov_deg=self._effective_hfov_deg,
                inside_cockpit=True,
            )
        if self._yielded:
            self.release_all(latch_buttons=True)
            self._snapped_connector = ""
            return HeadAimSnapshot(
                mode="yielded",
                passive_gaze=passive,
                effective_hfov_deg=self._effective_hfov_deg,
                inside_cockpit=True,
            )
        if hotas.free_aim:
            self.release_all(latch_buttons=True)
            self._snapped_connector = ""
            self._no_snap_since_t = None
            return HeadAimSnapshot(
                mode="free_aim",
                passive_gaze=passive,
                effective_hfov_deg=self._effective_hfov_deg,
                inside_cockpit=True,
            )
        return self._step_active_snap(
            sm_eye,
            sm_fwd,
            raw_cpt_eye,
            local_fwd,
            local_up,
            local_right,
            rect,
            hotas,
            passive,
            now,
        )

    def _step_active_snap(  # noqa: PLR0913, PLR0917
        self,
        sm_eye: tuple[float, float, float],
        sm_fwd: tuple[float, float, float],
        raw_cpt_eye: tuple[float, float, float],
        local_fwd: tuple[float, float, float],
        local_up: tuple[float, float, float],
        local_right: tuple[float, float, float],
        rect: tuple[int, int, int, int],
        hotas: HotasState,
        passive: SwitchGazeTarget | None,
        now: float,
    ) -> HeadAimSnapshot:
        cfg = self._config
        was_gesturing = self._left_held or self._right_held or self._wheel_dir != 0
        snapped = pick_gazed_switch(
            sm_eye,
            sm_fwd,
            self._targets,
            current_connector=self._snapped_connector,
            gesture_locked=was_gesturing,
            acquire_deg=cfg.acquire_deg,
            release_deg=cfg.release_deg,
            switch_margin_deg=cfg.switch_margin_deg,
            gesture_break_deg=cfg.gesture_break_deg,
        )
        if snapped is None:
            self._snapped_connector = ""
            if was_gesturing:
                self.release_all(latch_buttons=True)
            if self._check_auto_off(False, False, now):
                return HeadAimSnapshot(
                    mode="off",
                    passive_gaze=passive,
                    effective_hfov_deg=self._effective_hfov_deg,
                    inside_cockpit=True,
                )
            return HeadAimSnapshot(
                mode="active",
                passive_gaze=passive,
                effective_hfov_deg=self._effective_hfov_deg,
                inside_cockpit=True,
            )
        self._snapped_connector = snapped.connector
        self._no_snap_since_t = None
        client_left, client_top, width, height = rect
        proj = project_to_screen(
            (snapped.cx, snapped.cy, snapped.cz),
            raw_cpt_eye,
            local_fwd,
            local_up,
            local_right,
            self._effective_hfov_deg,
            width,
            height,
        )
        cursor_xy: tuple[int, int] | None = None
        if proj is not None:
            sx = client_left + round(proj[0])
            sy = client_top + round(proj[1])
            cursor_xy = (sx, sy)
            self._platform.send_mouse_move(sx, sy)
            self._last_written_cursor = cursor_xy
            snapped = snapped.model_copy(update={"screen_x": proj[0], "screen_y": proj[1]})
        self._update_click_actions(hotas, now)
        gesture_now = self._left_held or self._right_held or self._wheel_dir != 0
        return HeadAimSnapshot(
            mode="active",
            snapped=snapped,
            passive_gaze=passive,
            gesture_locked=gesture_now,
            cursor_screen_xy=cursor_xy,
            effective_hfov_deg=self._effective_hfov_deg,
            inside_cockpit=True,
        )
