# SPDX-License-Identifier: GPL-3.0-or-later
"""Win32 UpdateLayeredWindow 500x500 optical helmet halo overlay.

Renders a pure-luminance Gaussian ring centered on the foreground simulator
client rect with per-pixel premultiplied alpha (`ULW_ALPHA`, `AC_SRC_ALPHA`)
and zero mouse/keyboard focus interference. Uses pure stdlib (`zlib` + `struct`)
PNG decoding with zero Pillow runtime dependency.
"""

from __future__ import annotations

import contextlib
import ctypes
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

DEFAULT_HALO_MASK_PATH = Path(__file__).resolve().parent.parent / "assets" / "helmet_halo_mask.png"
DEFAULT_HALO_SIZE = 500
DEFAULT_SIM_PROCESSES: tuple[str, ...] = ("dcs.exe", "nuclearoption.exe", "falcon bms.exe")

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_COLOR_CHANNELS: dict[int, int] = {0: 1, 2: 3, 4: 2, 6: 4}

_WS_POPUP = 0x80000000
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_LAYERED = 0x00080000
_WS_EX_NOACTIVATE = 0x08000000
_HALO_EX_STYLE = (
    _WS_EX_LAYERED | _WS_EX_TRANSPARENT | _WS_EX_TOPMOST | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW
)
_SW_HIDE = 0
_SW_SHOWNOACTIVATE = 4
_ULW_ALPHA = 0x00000002
_AC_SRC_OVER = 0x00
_AC_SRC_ALPHA = 0x01
_DIB_RGB_COLORS = 0
_BI_RGB = 0
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class HaloVisualLike(Protocol):
    """Structural contract matching dcsctl.core.helmet_ui.HaloVisual."""

    @property
    def visible(self) -> bool: ...

    @property
    def rgb(self) -> tuple[int, int, int]: ...

    @property
    def opacity(self) -> float: ...


class LayeredWindowBackend(Protocol):
    """Platform backend interface for creating and updating a layered halo window."""

    def create_window(self, width: int, height: int) -> int: ...

    def foreground_client_rect(
        self, sim_processes: tuple[str, ...]
    ) -> tuple[int, int, int, int] | None: ...

    def update_layered(self, hwnd: int, rect: tuple[int, int, int, int], bgra: bytes) -> bool: ...

    def show_window(self, hwnd: int, visible: bool) -> None: ...

    def destroy_window(self, hwnd: int) -> None: ...


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter_scanlines(
    raw: bytes, width: int, height: int, bpp: int
) -> npt.NDArray[np.uint8] | None:
    stride = width * bpp
    expected = height * (stride + 1)
    if len(raw) != expected:
        return None
    out = bytearray(height * stride)
    prev = bytearray(stride)
    for y in range(height):
        src_off = y * (stride + 1)
        ftype = raw[src_off]
        row = bytearray(raw[src_off + 1 : src_off + 1 + stride])
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up_left = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth_predictor(left, prev[i], up_left)) & 0xFF
        else:
            return None
        dst_off = y * stride
        out[dst_off : dst_off + stride] = row
        prev = row
    return np.frombuffer(bytes(out), dtype=np.uint8).reshape(height, width, bpp)


def _parse_png_chunks(data: bytes) -> tuple[int, int, int, bytes] | None:
    if len(data) < 33 or data[:8] != _PNG_SIGNATURE:
        return None
    pos = 8
    width = 0
    height = 0
    color_type = -1
    idat_parts: list[bytes] = []
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_end = pos + 8 + length
        if chunk_end + 4 > len(data):
            return None
        payload = data[pos + 8 : chunk_end]
        pos = chunk_end + 4
        if chunk_type == b"IHDR":
            if length != 13:
                return None
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            valid = (
                width > 0
                and height > 0
                and bit_depth == 8
                and color_type in _COLOR_CHANNELS
                and comp == 0
                and filt == 0
                and interlace == 0
            )
            if not valid:
                return None
        elif chunk_type == b"IDAT":
            idat_parts.append(payload)
        elif chunk_type == b"IEND":
            break
    if width <= 0 or not idat_parts:
        return None
    return (width, height, color_type, b"".join(idat_parts))


def _pixels_to_luminance(pixels: npt.NDArray[np.uint8], color_type: int) -> npt.NDArray[np.float32]:
    pf = pixels.astype(np.float32) / 255.0
    if color_type == 0:
        lum: npt.NDArray[np.float32] = pf[:, :, 0]
    elif color_type == 2:
        lum = 0.299 * pf[:, :, 0] + 0.587 * pf[:, :, 1] + 0.114 * pf[:, :, 2]
    elif color_type == 4:
        lum = pf[:, :, 0] * pf[:, :, 1]
    else:
        lum = (0.299 * pf[:, :, 0] + 0.587 * pf[:, :, 1] + 0.114 * pf[:, :, 2]) * pf[:, :, 3]
    return np.clip(lum, 0.0, 1.0).astype(np.float32)


def _decode_png_luminance(data: bytes) -> npt.NDArray[np.float32] | None:
    parsed = _parse_png_chunks(data)
    if parsed is None:
        return None
    width, height, color_type, compressed = parsed
    try:
        raw = zlib.decompress(compressed)
    except zlib.error:
        return None
    pixels = _unfilter_scanlines(raw, width, height, _COLOR_CHANNELS[color_type])
    if pixels is None:
        return None
    return _pixels_to_luminance(pixels, color_type)


def _fallback_halo_mask(size: int = DEFAULT_HALO_SIZE) -> npt.NDArray[np.float32]:
    coords = np.arange(size, dtype=np.float32) - (size - 1) * 0.5
    yy, xx = np.meshgrid(coords, coords, indexing="ij")
    dist = np.hypot(xx, yy)
    ring_radius = size * 0.345
    sigma = size * 0.072
    ring = np.exp(-0.5 * ((dist - ring_radius) / sigma) ** 2).astype(np.float32)
    return np.where(ring < 1e-3, np.float32(0.0), ring).astype(np.float32)


def load_halo_mask(path: Path = DEFAULT_HALO_MASK_PATH) -> npt.NDArray[np.float32]:
    """Load a normalized [0.0, 1.0] float32 halo mask PNG with radial Gaussian fallback."""
    try:
        data = path.read_bytes()
    except OSError:
        return _fallback_halo_mask()
    decoded = _decode_png_luminance(data)
    if decoded is None:
        return _fallback_halo_mask()
    return decoded


def render_halo_bgra(
    mask: npt.NDArray[np.float32], rgb: tuple[int, int, int], opacity: float
) -> bytes:
    """Render premultiplied BGRA bytes from a normalized luminance mask without sky darkening."""
    op = max(0.0, min(1.0, float(opacity)))
    h, w = mask.shape
    if op <= 0.0:
        return bytes(h * w * 4)
    clamped_mask = np.clip(mask.astype(np.float32, copy=False), 0.0, 1.0)
    alpha_f = clamped_mask * op
    alpha_u8 = np.rint(alpha_f * 255.0).clip(0.0, 255.0).astype(np.uint8)
    r_c = max(0, min(255, int(rgb[0])))
    g_c = max(0, min(255, int(rgb[1])))
    b_c = max(0, min(255, int(rgb[2])))
    af = alpha_u8.astype(np.float32) / 255.0
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[:, :, 0] = np.minimum(alpha_u8, np.rint(b_c * af).astype(np.uint8))
    out[:, :, 1] = np.minimum(alpha_u8, np.rint(g_c * af).astype(np.uint8))
    out[:, :, 2] = np.minimum(alpha_u8, np.rint(r_c * af).astype(np.uint8))
    out[:, :, 3] = alpha_u8
    return out.tobytes()


class _NullLayeredBackend:
    """Safe no-op backend used on non-Windows hosts or when Win32 is unavailable."""

    def create_window(self, width: int, height: int) -> int:
        _ = (width, height)
        return 0

    def foreground_client_rect(
        self, sim_processes: tuple[str, ...]
    ) -> tuple[int, int, int, int] | None:
        _ = sim_processes
        return None

    def update_layered(self, hwnd: int, rect: tuple[int, int, int, int], bgra: bytes) -> bool:
        _ = (hwnd, rect, bgra)
        return False

    def show_window(self, hwnd: int, visible: bool) -> None:
        _ = (hwnd, visible)

    def destroy_window(self, hwnd: int) -> None:
        _ = hwnd


class _Win32LayeredBackend:  # pragma: no cover - Windows HWND / GDI API
    """Win32 UpdateLayeredWindow backend with deterministic GDI handle lifecycle."""

    _class_registered = False
    _class_name = "Joker2HelmetHaloWindow"
    _wndproc_ref: object | None = None

    def __init__(self) -> None:
        from ctypes import wintypes  # noqa: PLC0415

        self._wintypes = wintypes
        win_dll: Any = getattr(ctypes, "WinDLL")  # noqa: B009 - Windows-only ctypes attr
        self._user32 = win_dll("user32", use_last_error=True)
        self._gdi32 = win_dll("gdi32", use_last_error=True)
        self._kernel32 = win_dll("kernel32", use_last_error=True)
        self._wndproc: object | None = None
        self._surfaces: dict[int, tuple[int, int, int, int, int, int, int]] = {}
        self._configure_api()

    def _configure_api(self) -> None:
        wt = self._wintypes
        self._user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        self._user32.DefWindowProcW.restype = ctypes.c_ssize_t
        self._user32.CreateWindowExW.argtypes = [
            wt.DWORD,
            wt.LPCWSTR,
            wt.LPCWSTR,
            wt.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wt.HWND,
            wt.HMENU,
            wt.HINSTANCE,
            wt.LPVOID,
        ]
        self._user32.CreateWindowExW.restype = wt.HWND
        self._user32.DestroyWindow.argtypes = [wt.HWND]
        self._user32.DestroyWindow.restype = wt.BOOL
        self._user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
        self._user32.ShowWindow.restype = wt.BOOL
        self._user32.GetForegroundWindow.argtypes = []
        self._user32.GetForegroundWindow.restype = wt.HWND
        self._user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        self._user32.GetWindowThreadProcessId.restype = wt.DWORD
        self._user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        self._user32.GetClientRect.restype = wt.BOOL
        self._user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
        self._user32.ClientToScreen.restype = wt.BOOL
        self._user32.GetDC.argtypes = [wt.HWND]
        self._user32.GetDC.restype = wt.HDC
        self._user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        self._user32.ReleaseDC.restype = ctypes.c_int
        self._gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
        self._gdi32.CreateCompatibleDC.restype = wt.HDC
        self._gdi32.DeleteDC.argtypes = [wt.HDC]
        self._gdi32.DeleteDC.restype = wt.BOOL
        self._gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        self._gdi32.SelectObject.restype = wt.HGDIOBJ
        self._gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
        self._gdi32.DeleteObject.restype = wt.BOOL
        self._gdi32.CreateDIBSection.argtypes = [
            wt.HDC,
            ctypes.c_void_p,
            wt.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            wt.HANDLE,
            wt.DWORD,
        ]
        self._gdi32.CreateDIBSection.restype = wt.HBITMAP
        self._user32.RegisterClassExW.argtypes = [ctypes.c_void_p]
        self._user32.RegisterClassExW.restype = wt.ATOM
        self._user32.UpdateLayeredWindow.argtypes = [
            wt.HWND,
            wt.HDC,
            ctypes.POINTER(wt.POINT),
            ctypes.POINTER(wt.SIZE),
            wt.HDC,
            ctypes.POINTER(wt.POINT),
            wt.COLORREF,
            ctypes.c_void_p,
            wt.DWORD,
        ]
        self._user32.UpdateLayeredWindow.restype = wt.BOOL
        self._user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wt.MSG),
            wt.HWND,
            wt.UINT,
            wt.UINT,
            wt.UINT,
        ]
        self._user32.PeekMessageW.restype = wt.BOOL
        self._user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        self._user32.TranslateMessage.restype = wt.BOOL
        self._user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        self._user32.DispatchMessageW.restype = ctypes.c_ssize_t
        self._kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        self._kernel32.GetModuleHandleW.restype = wt.HMODULE
        self._kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        self._kernel32.OpenProcess.restype = wt.HANDLE
        self._kernel32.QueryFullProcessImageNameW.argtypes = [
            wt.HANDLE,
            wt.DWORD,
            wt.LPWSTR,
            ctypes.POINTER(wt.DWORD),
        ]
        self._kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
        self._kernel32.CloseHandle.argtypes = [wt.HANDLE]
        self._kernel32.CloseHandle.restype = wt.BOOL

    def _ensure_class(self) -> int:
        wt = self._wintypes
        hinst = int(self._kernel32.GetModuleHandleW(None) or 0)
        if _Win32LayeredBackend._class_registered:
            return hinst
        win_functype: Any = getattr(ctypes, "WINFUNCTYPE")  # noqa: B009 - Windows-only attr
        wndproc_t = win_functype(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

        class _WndClassExW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wt.UINT),
                ("style", wt.UINT),
                ("lpfnWndProc", wndproc_t),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR),
                ("hIconSm", wt.HICON),
            ]

        def _proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        _Win32LayeredBackend._wndproc_ref = wndproc_t(_proc)
        self._wndproc = _Win32LayeredBackend._wndproc_ref
        wc = _WndClassExW()
        wc.cbSize = ctypes.sizeof(_WndClassExW)
        wc.lpfnWndProc = _Win32LayeredBackend._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name
        self._user32.RegisterClassExW(ctypes.byref(wc))
        _Win32LayeredBackend._class_registered = True
        return hinst

    def create_window(self, width: int, height: int) -> int:
        hinst = self._ensure_class()
        hwnd = int(
            self._user32.CreateWindowExW(
                _HALO_EX_STYLE,
                self._class_name,
                "",
                _WS_POPUP,
                0,
                0,
                width,
                height,
                None,
                None,
                hinst,
                None,
            )
            or 0
        )
        return hwnd

    def _foreground_process_name(self, hwnd: int) -> str | None:
        wt = self._wintypes
        pid = wt.DWORD(0)
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        proc = self._kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not proc:
            return None
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wt.DWORD(len(buf))
            if not self._kernel32.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(size)):
                return None
            return Path(buf.value).name.lower()
        finally:
            self._kernel32.CloseHandle(proc)

    def foreground_client_rect(
        self, sim_processes: tuple[str, ...]
    ) -> tuple[int, int, int, int] | None:
        wt = self._wintypes
        hwnd = int(self._user32.GetForegroundWindow() or 0)
        if not hwnd:
            return None
        if sim_processes:
            exe_name = self._foreground_process_name(hwnd)
            if exe_name is None or exe_name not in {p.lower() for p in sim_processes}:
                return None
        rect = wt.RECT()
        pt = wt.POINT(0, 0)
        ok = bool(self._user32.GetClientRect(hwnd, ctypes.byref(rect))) and bool(
            self._user32.ClientToScreen(hwnd, ctypes.byref(pt))
        )
        if not ok:
            return None
        rw = int(rect.right - rect.left)
        rh = int(rect.bottom - rect.top)
        return (int(pt.x), int(pt.y), rw, rh) if (rw > 0 and rh > 0) else None

    def _acquire_surface(
        self, hwnd: int, width: int, height: int
    ) -> tuple[int, int, int, int, int, int, int] | None:
        existing = self._surfaces.get(hwnd)
        if existing is not None and existing[5] == width and existing[6] == height:
            return existing
        if existing is not None:
            self._release_surface(hwnd)
        wt = self._wintypes

        class _BitmapInfoHeader(ctypes.Structure):
            _fields_ = [
                ("biSize", wt.DWORD),
                ("biWidth", wt.LONG),
                ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD),
            ]

        class _BitmapInfo(ctypes.Structure):
            _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wt.DWORD * 3)]

        screen_dc = int(self._user32.GetDC(None) or 0)
        if not screen_dc:
            return None
        mem_dc = int(self._gdi32.CreateCompatibleDC(screen_dc) or 0)
        if not mem_dc:
            self._user32.ReleaseDC(None, screen_dc)
            return None
        bmi = _BitmapInfo()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = _BI_RGB
        bits_ptr = ctypes.c_void_p()
        dib = int(
            self._gdi32.CreateDIBSection(
                mem_dc,
                ctypes.byref(bmi),
                _DIB_RGB_COLORS,
                ctypes.byref(bits_ptr),
                None,
                0,
            )
            or 0
        )
        if not dib or not bits_ptr.value:
            if dib:
                self._gdi32.DeleteObject(dib)
            self._gdi32.DeleteDC(mem_dc)
            self._user32.ReleaseDC(None, screen_dc)
            return None
        old_obj = int(self._gdi32.SelectObject(mem_dc, dib) or 0)
        surf = (screen_dc, mem_dc, dib, old_obj, int(bits_ptr.value), width, height)
        self._surfaces[hwnd] = surf
        return surf

    def _release_surface(self, hwnd: int) -> None:
        surf = self._surfaces.pop(hwnd, None)
        if surf is None:
            return
        screen_dc, mem_dc, dib, old_obj, _, _, _ = surf
        if old_obj:
            self._gdi32.SelectObject(mem_dc, old_obj)
        self._gdi32.DeleteObject(dib)
        self._gdi32.DeleteDC(mem_dc)
        self._user32.ReleaseDC(None, screen_dc)

    def update_layered(self, hwnd: int, rect: tuple[int, int, int, int], bgra: bytes) -> bool:
        x, y, width, height = rect
        if len(bgra) != width * height * 4:
            return False
        surf = self._acquire_surface(hwnd, width, height)
        if surf is None:
            return False
        wt = self._wintypes

        class _BlendFunction(ctypes.Structure):
            _fields_ = [
                ("BlendOp", ctypes.c_byte),
                ("BlendFlags", ctypes.c_byte),
                ("SourceConstantAlpha", ctypes.c_byte),
                ("AlphaFormat", ctypes.c_byte),
            ]

        screen_dc, mem_dc, _, _, bits_addr, _, _ = surf
        ctypes.memmove(bits_addr, bgra, len(bgra))
        pt_dst = wt.POINT(x, y)
        pt_src = wt.POINT(0, 0)
        size = wt.SIZE(width, height)
        blend = _BlendFunction(_AC_SRC_OVER, 0, -1, _AC_SRC_ALPHA)
        return bool(
            self._user32.UpdateLayeredWindow(
                hwnd,
                screen_dc,
                ctypes.byref(pt_dst),
                ctypes.byref(size),
                mem_dc,
                ctypes.byref(pt_src),
                0,
                ctypes.byref(blend),
                _ULW_ALPHA,
            )
        )

    def show_window(self, hwnd: int, visible: bool) -> None:
        self._user32.ShowWindow(hwnd, _SW_SHOWNOACTIVATE if visible else _SW_HIDE)

    def pump_messages(self) -> None:
        """Drain pending Win32 messages on the HWND-owning thread without blocking."""
        msg = self._wintypes.MSG()
        while self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            self._user32.TranslateMessage(ctypes.byref(msg))
            self._user32.DispatchMessageW(ctypes.byref(msg))

    def destroy_window(self, hwnd: int) -> None:
        self._release_surface(hwnd)
        self._user32.DestroyWindow(hwnd)


def _default_backend() -> LayeredWindowBackend:
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            return _Win32LayeredBackend()
    return _NullLayeredBackend()


class HelmetOverlay:
    """Dedicated click-through 500x500 optical helmet halo overlay."""

    def __init__(
        self,
        *,
        mask_path: Path | None = None,
        enabled: bool = True,
        backend: LayeredWindowBackend | None = None,
        sim_processes: tuple[str, ...] = DEFAULT_SIM_PROCESSES,
    ) -> None:
        self._mask = load_halo_mask(DEFAULT_HALO_MASK_PATH if mask_path is None else mask_path)
        self._height, self._width = int(self._mask.shape[0]), int(self._mask.shape[1])
        self._enabled = enabled
        self._backend: LayeredWindowBackend = _default_backend() if backend is None else backend
        self._sim_processes = sim_processes
        self._hwnd = 0
        self._visible = False
        self._last_rect: tuple[int, int, int, int] | None = None
        self._last_frame: tuple[int, int, tuple[int, int, int], int] | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def size(self) -> tuple[int, int]:
        return (self._width, self._height)

    @property
    def last_rect(self) -> tuple[int, int, int, int] | None:
        return self._last_rect

    def sim_client_rect(self) -> tuple[int, int, int, int] | None:
        """Query the foreground simulator client rect in screen coordinates."""
        rect = self._backend.foreground_client_rect(self._sim_processes)
        self._last_rect = rect
        return rect

    def is_sim_foreground(self) -> bool:
        """Return True when a configured simulator window is currently foreground."""
        return self.sim_client_rect() is not None

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.close()

    def render(
        self,
        *,
        visible: bool,
        rgb: tuple[int, int, int],
        opacity: float,
        target_rect: tuple[int, int, int, int] | None = None,
    ) -> bool:
        """Render or hide the centered 500x500 optical halo."""
        clamped_opacity = max(0.0, min(1.0, float(opacity)))
        if not self._enabled or not visible or clamped_opacity <= 0.0:
            self.hide()
            return False
        rect = self.sim_client_rect() if target_rect is None else target_rect
        if rect is None:
            self.hide()
            return False
        left, top, rw, rh = rect
        x = left + (rw - self._width) // 2
        y = top + (rh - self._height) // 2
        if self._hwnd == 0:
            self._hwnd = self._backend.create_window(self._width, self._height)
            if self._hwnd == 0:
                return False
        opacity_key = round(clamped_opacity * 1000.0)
        frame_key = (x, y, rgb, opacity_key)
        if self._visible and self._last_frame == frame_key:
            return True
        bgra = render_halo_bgra(self._mask, rgb, clamped_opacity)
        ok = self._backend.update_layered(self._hwnd, (x, y, self._width, self._height), bgra)
        if not ok:
            self.hide()
            return False
        if not self._visible:
            self._backend.show_window(self._hwnd, True)
            self._visible = True
        self._last_frame = frame_key
        return True

    def apply_visual(
        self,
        visual: HaloVisualLike,
        *,
        target_rect: tuple[int, int, int, int] | None = None,
    ) -> bool:
        """Apply a HaloVisual directly to the layered overlay."""
        return self.render(
            visible=visual.visible,
            rgb=visual.rgb,
            opacity=visual.opacity,
            target_rect=target_rect,
        )

    def hide(self) -> None:
        """Hide the overlay window without destroying cached resources."""
        if self._hwnd != 0 and self._visible:
            self._backend.show_window(self._hwnd, False)
            self._visible = False
            self._last_frame = None

    def pump_messages(self) -> None:
        """Pump Win32 messages on the HWND-owning thread when supported by the backend."""
        pump = getattr(self._backend, "pump_messages", None)
        if callable(pump):
            pump()

    def close(self) -> None:
        """Destroy the layered window and release all GDI handles cleanly."""
        hwnd = self._hwnd
        self._hwnd = 0
        self._visible = False
        self._last_frame = None
        if hwnd != 0:
            self._backend.destroy_window(hwnd)
