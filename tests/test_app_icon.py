# SPDX-License-Identifier: GPL-3.0-or-later
"""Packaged artwork and shell integration without opening or changing live windows."""

import ctypes
import struct
import tkinter as tk
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import pytest

from dcsctl.adapters import app_icon


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_taskbar_identity_is_windows_only(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    set_id = MagicMock()
    monkeypatch.setattr(app_icon, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(shell32=SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=set_id)),
        raising=False,
    )
    app_icon.prepare_taskbar()
    if platform == "win32":
        set_id.assert_called_once_with("range-et.Joker2")
        assert set_id.argtypes == [ctypes.c_wchar_p]
        assert set_id.restype == ctypes.c_long
    else:
        set_id.assert_not_called()


def test_unavailable_shell_does_not_prevent_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    set_id = MagicMock(side_effect=OSError("shell unavailable"))
    monkeypatch.setattr(app_icon, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(shell32=SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=set_id)),
        raising=False,
    )
    app_icon.prepare_taskbar()
    set_id.assert_called_once()


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_packaged_icon_applies_to_window_and_dialogs(
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
) -> None:
    root = MagicMock()
    photo = MagicMock()
    monkeypatch.setattr(app_icon, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(tk, "PhotoImage", photo)
    result = app_icon.set_window_icon(root)
    assert result is photo.return_value
    assert photo.call_args.kwargs["master"] is root
    png = Path(photo.call_args.kwargs["file"])
    assert png.name == "joker2-icon.png"
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    root.iconphoto.assert_called_once_with(True, result)
    # Windows' default bitmap can replace the photo with a generic shell icon.
    # The photo must be the final icon-setting operation, on every platform.
    assert root.method_calls[-1] == call.iconphoto(True, result)
    if platform == "win32":
        ico = Path(root.iconbitmap.call_args.kwargs["default"])
        assert ico.name == "joker2.ico"
        assert ico.read_bytes()[:4] == b"\0\0\x01\0"
    else:
        root.iconbitmap.assert_not_called()


def test_artwork_formats_and_windows_icon_sizes_are_packaged() -> None:
    assets = files("dcsctl").joinpath("assets")
    for name, size in (("joker2-card.png", 1254), ("joker2-icon.png", 128)):
        data = assets.joinpath(name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", data[16:24]) == (size, size)
        assert data[25] == 6  # PNG color type RGBA preserves transparency.
    ico = assets.joinpath("joker2.ico").read_bytes()
    assert struct.unpack("<HHH", ico[:6]) == (0, 1, 7)
    assert {ico[6 + 16 * index] or 256 for index in range(7)} == {16, 24, 32, 48, 64, 128, 256}
