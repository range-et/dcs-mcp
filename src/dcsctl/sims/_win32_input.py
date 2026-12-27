# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared Win32 process/focus checks and SendInput helpers for optional simulator plugins."""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import PureWindowsPath
from typing import Any

from dcsctl.core.errors import IoError

_U16, _U32, _I32, _VP, _SZ = (
    ctypes.c_uint16,
    ctypes.c_uint32,
    ctypes.c_int32,
    ctypes.c_void_p,
    ctypes.c_size_t,
)
_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_INVALID_HANDLE_VALUE = _VP(-1).value
_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = (
        ("dw_size", _U32),
        ("cnt_usage", _U32),
        ("th32_process_id", _U32),
        ("th32_default_heap_id", _SZ),
        ("th32_module_id", _U32),
        ("cnt_threads", _U32),
        ("th32_parent_process_id", _U32),
        ("pc_pri_class_base", _I32),
        ("dw_flags", _U32),
        ("sz_exe_file", ctypes.c_wchar * 260),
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
        ("w_vk", _U16),
        ("w_scan", _U16),
        ("dw_flags", _U32),
        ("time", _U32),
        ("dw_extra_info", _SZ),
    )


class _HardwareInput(ctypes.Structure):
    _fields_ = (("u_msg", _U32), ("w_param_l", _U16), ("w_param_h", _U16))


class _InputUnion(ctypes.Union):
    _fields_ = (("mi", _MouseInput), ("ki", _KeybdInput), ("hi", _HardwareInput))


class _Input(ctypes.Structure):
    _fields_ = (("type", _U32), ("union", _InputUnion))


def _is_windows() -> bool:
    platform: str = sys.platform
    return platform == "win32"


def _win_dll(name: str, specs: tuple[tuple[str, tuple[Any, ...], Any], ...]) -> Any:
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is None:
        raise OSError("Win32 WinDLL is only supported on Windows.")
    dll = win_dll(name, use_last_error=True)
    for fn_name, argtypes, restype in specs:
        fn = getattr(dll, fn_name)
        fn.argtypes = argtypes
        fn.restype = restype
    return dll


def _require_focused_user32(
    image_name: str,
    is_foreground: Callable[[str], bool] | None,
) -> Any:
    if not _is_windows():
        raise OSError("Win32 SendInput is only supported on Windows.")
    fg_check = is_foreground_process if is_foreground is None else is_foreground
    if not fg_check(image_name):
        raise IoError(f"{image_name} window is not focused; skipping key input.")
    return _win_dll(
        "user32",
        (
            ("MapVirtualKeyW", (_U32, _U32), _U32),
            ("SendInput", (_U32, ctypes.POINTER(_Input), _I32), _U32),
        ),
    )


def _send_one_key(user32: Any, vk: int, scan: int, flags: int) -> None:
    inp = _Input(
        type=_INPUT_KEYBOARD,
        union=_InputUnion(ki=_KeybdInput(w_vk=vk, w_scan=scan, dw_flags=flags)),
    )
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_Input)) != 1:
        get_err: Any = getattr(ctypes, "get_last_error", int)
        raise OSError(f"Win32 SendInput failed (err={get_err()})")


def is_process_running(image_name: str) -> bool:
    """Return True if a Windows process matching ``image_name`` is currently running."""
    if not _is_windows():
        return False
    pe_ptr = ctypes.POINTER(_ProcessEntry32W)
    k32 = _win_dll(
        "kernel32",
        (
            ("CreateToolhelp32Snapshot", (_U32, _U32), _VP),
            ("Process32FirstW", (_VP, pe_ptr), _I32),
            ("Process32NextW", (_VP, pe_ptr), _I32),
            ("CloseHandle", (_VP,), _I32),
        ),
    )
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        return False
    try:
        entry = _ProcessEntry32W(dw_size=ctypes.sizeof(_ProcessEntry32W))
        target = image_name.lower()
        ok = bool(k32.Process32FirstW(snap, ctypes.byref(entry)))
        while ok:
            if entry.sz_exe_file.lower() == target:
                return True
            ok = bool(k32.Process32NextW(snap, ctypes.byref(entry)))
        return False
    finally:
        k32.CloseHandle(snap)


def is_foreground_process(image_name: str) -> bool:
    """Return True iff the current Win32 foreground window belongs to ``image_name``."""
    if not _is_windows():
        return False
    u32_ptr = ctypes.POINTER(_U32)
    u32 = _win_dll(
        "user32",
        (
            ("GetForegroundWindow", (), _VP),
            ("GetWindowThreadProcessId", (_VP, u32_ptr), _U32),
        ),
    )
    hwnd = u32.GetForegroundWindow()
    pid = _U32(0)
    if hwnd:
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return False
    k32 = _win_dll(
        "kernel32",
        (
            ("OpenProcess", (_U32, _I32, _U32), _VP),
            ("QueryFullProcessImageNameW", (_VP, _U32, ctypes.c_wchar_p, u32_ptr), _I32),
            ("CloseHandle", (_VP,), _I32),
        ),
    )
    proc = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid.value)
    if not proc:
        return False
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = _U32(len(buf))
        if not k32.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(size)):
            return False
        return PureWindowsPath(buf.value).name.lower() == image_name.lower()
    finally:
        k32.CloseHandle(proc)


def dispatch_key_events(
    events: Sequence[tuple[int, bool, bool]],
    emit: Callable[[int, bool, bool], None],
    modifier_scancodes: frozenset[int] = frozenset(),
    *,
    hold_s: float = 0.03,
    sleep: Callable[[float], None] | None = None,
) -> None:
    """Emit key events while tracking all pressed keys so finally always releases them."""
    _ = modifier_scancodes
    wait = time.sleep if sleep is None else sleep
    pressed: list[tuple[int, bool]] = []
    try:
        for idx, (scancode, extended, keyup) in enumerate(events):
            emit(scancode, extended, keyup)
            key = (scancode, extended)
            if not keyup:
                pressed.append(key)
            elif key in pressed:
                pressed.remove(key)
            if hold_s > 0.0 and (not keyup or (not pressed and idx + 1 < len(events))):
                wait(hold_s)
    finally:
        for key_sc, key_ext in reversed(pressed):
            with contextlib.suppress(OSError):
                emit(key_sc, key_ext, True)


def send_scancode_events(
    image_name: str,
    events: Sequence[tuple[int, bool, bool]],
    modifier_scancodes: frozenset[int],
    *,
    hold_s: float = 0.03,
    is_foreground: Callable[[str], bool] | None = None,
) -> None:
    """Dispatch DirectInput-compatible scan codes via Win32 SendInput when focused."""
    fg_check = is_foreground or is_foreground_process
    user32 = _require_focused_user32(image_name, fg_check)

    def _emit(scancode: int, extended: bool, keyup: bool) -> None:
        if not keyup and not fg_check(image_name):
            raise IoError(
                f"{image_name} lost foreground focus during input dispatch; aborting safely."
            )
        flags = _KEYEVENTF_SCANCODE
        if extended:
            flags |= _KEYEVENTF_EXTENDEDKEY
        if keyup:
            flags |= _KEYEVENTF_KEYUP
        _send_one_key(user32, 0, scancode, flags)

    dispatch_key_events(events, _emit, modifier_scancodes, hold_s=hold_s)


def send_vk_chord(
    image_name: str,
    keys: Sequence[tuple[int, bool]],
    *,
    hold_s: float = 0.03,
    is_foreground: Callable[[str], bool] | None = None,
) -> None:
    """Dispatch a VK + extended-key chord via Win32 SendInput when focused."""
    fg_check = is_foreground or is_foreground_process
    user32 = _require_focused_user32(image_name, fg_check)

    def _emit(vk: int, extended: bool, keyup: bool) -> None:
        if not keyup and not fg_check(image_name):
            raise IoError(
                f"{image_name} lost foreground focus during input dispatch; aborting safely."
            )
        scan = int(user32.MapVirtualKeyW(vk, 0)) & 0xFFFF
        flags = (_KEYEVENTF_KEYUP if keyup else 0) | (_KEYEVENTF_EXTENDEDKEY if extended else 0)
        _send_one_key(user32, vk, scan, flags)

    pressed: list[tuple[int, bool]] = []
    try:
        for vk, extended in keys:
            _emit(vk, extended, False)
            pressed.append((vk, extended))
        if hold_s > 0.0:
            time.sleep(hold_s)
    finally:
        for vk, extended in reversed(pressed):
            with contextlib.suppress(OSError):
                _emit(vk, extended, True)
    if hold_s > 0.0:
        time.sleep(hold_s)
