# SPDX-License-Identifier: GPL-3.0-or-later
"""Packaged Joker 2 artwork, Windows taskbar identity, and dark DWM window chrome."""

import contextlib
import ctypes
import sys
import tkinter as tk
from importlib.resources import as_file, files

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36


def _hex_to_colorref(color: str) -> int:
    """Convert #RRGGBB into a Win32 COLORREF (0x00BBGGRR)."""
    cleaned = color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6-digit hex color, got {color!r}.")
    red = int(cleaned[0:2], 16)
    green = int(cleaned[2:4], 16)
    blue = int(cleaned[4:6], 16)
    return (blue << 16) | (green << 8) | red


def prepare_taskbar() -> None:
    """Keep the companion separate from other Python windows on Windows."""
    if sys.platform == "win32":
        try:
            set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            set_id.argtypes = [ctypes.c_wchar_p]
            set_id.restype = ctypes.c_long
            set_id("range-et.Joker2")
        except OSError:
            # A shell integration failure must not prevent local chat from opening.
            pass


def apply_dark_titlebar(
    window: tk.Misc,
    bg_hex: str,
    border_hex: str,
    text_hex: str,
) -> None:
    """Apply dark Windows 10/11 DWM title bar, border, and caption colors when available."""
    if sys.platform == "win32":
        try:
            caption = _hex_to_colorref(bg_hex)
            border = _hex_to_colorref(border_hex)
            text = _hex_to_colorref(text_hex)
            window.update_idletasks()
            raw_id = window.winfo_id()
            if not isinstance(raw_id, int) or raw_id <= 0:
                return
            user32 = ctypes.windll.user32
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.GetParent.restype = ctypes.c_void_p
            hwnd = int(user32.GetParent(raw_id) or raw_id)
            dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
            dwm.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
            dwm.restype = ctypes.c_long
            for attr, val in (
                (_DWMWA_USE_IMMERSIVE_DARK_MODE, 1),
                (_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD, 1),
                (_DWMWA_CAPTION_COLOR, caption),
                (_DWMWA_BORDER_COLOR, border),
                (_DWMWA_TEXT_COLOR, text),
            ):
                cval = ctypes.c_int(val)
                with contextlib.suppress(OSError):
                    dwm(hwnd, attr, ctypes.byref(cval), ctypes.sizeof(cval))
        except (AttributeError, OSError, TypeError, ValueError, tk.TclError):
            pass


def set_window_icon(root: tk.Tk) -> tk.PhotoImage:
    """Set the default icon for this window and its child dialogs; retain the return value."""
    assets = files("dcsctl").joinpath("assets")
    with as_file(assets.joinpath("joker2-icon.png")) as png:
        icon = tk.PhotoImage(master=root, file=str(png))
    if sys.platform == "win32":
        with as_file(assets.joinpath("joker2.ico")) as ico:
            root.iconbitmap(default=str(ico))  # type: ignore[no-untyped-call]
    # Apply the photo last: Windows iconbitmap can replace it with a shell fallback.
    root.iconphoto(True, icon)
    return icon
