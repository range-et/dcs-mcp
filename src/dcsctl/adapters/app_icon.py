# SPDX-License-Identifier: GPL-3.0-or-later
"""Packaged Joker 2 artwork and Windows taskbar identity."""

import ctypes
import sys
import tkinter as tk
from importlib.resources import as_file, files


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
