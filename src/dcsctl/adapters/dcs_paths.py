# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only discovery of DCS user directories under Windows "Saved Games".

Nothing here opens, parses, or writes DCS files; it lists directory names only.
"""

import os
import sys
from pathlib import Path

from dcsctl.core.errors import NotFoundError, UnsupportedPlatformError
from dcsctl.core.models import DcsUserDir


def local_data_dir(*parts: str) -> Path:
    """Resolve a path under ``%LOCALAPPDATA%/dcsctl`` (falling back to ``~/AppData/Local``)."""
    raw = os.environ.get("LOCALAPPDATA")
    base = Path(raw) if raw else Path.home() / "AppData" / "Local"
    return base.joinpath("dcsctl", *parts)


def saved_games_dir() -> Path:
    """The current user's Saved Games known folder (it may have been relocated)."""
    # Both branches sit under a platform check so mypy accepts either platform.
    if sys.platform == "win32":
        return _known_folder_saved_games()
    else:
        raise UnsupportedPlatformError(
            f"Saved Games discovery requires Windows; this is {sys.platform}. "
            "Pass --saved-games to inspect a directory explicitly."
        )


def find_dcs_user_dirs(saved_games: Path) -> tuple[DcsUserDir, ...]:
    """DCS user directories in ``saved_games``: ``DCS`` and ``DCS.<variant>``."""
    if not saved_games.is_dir():
        raise NotFoundError(f"Not a directory: {saved_games}")
    found: list[DcsUserDir] = []
    for child in sorted(saved_games.iterdir(), key=lambda p: p.name.casefold()):
        name = child.name.casefold()
        if not child.is_dir() or not (name == "dcs" or name.startswith("dcs.")):
            continue
        input_dir = child / "Config" / "Input"
        has_input = input_dir.is_dir()
        profiles = (
            tuple(sorted((p.name for p in input_dir.iterdir() if p.is_dir()), key=str.casefold))
            if has_input
            else ()
        )
        found.append(
            DcsUserDir(
                name=child.name,
                path=str(child),
                has_input_config=has_input,
                input_profiles=profiles,
            )
        )
    return tuple(found)


if sys.platform == "win32":
    import ctypes
    import uuid
    from ctypes import wintypes

    _FOLDERID_SAVED_GAMES = uuid.UUID("4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4")

    class _Guid(ctypes.Structure):
        _fields_ = (
            ("data1", wintypes.DWORD),
            ("data2", wintypes.WORD),
            ("data3", wintypes.WORD),
            ("data4", ctypes.c_ubyte * 8),
        )

    def _known_folder_saved_games() -> Path:
        guid = _Guid.from_buffer_copy(_FOLDERID_SAVED_GAMES.bytes_le)
        shell32 = ctypes.windll.shell32
        shell32.SHGetKnownFolderPath.argtypes = (
            ctypes.POINTER(_Guid),
            wintypes.DWORD,
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_wchar_p),
        )
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        result = ctypes.c_wchar_p()
        hresult = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(result))
        try:
            if hresult != 0 or result.value is None:
                raise NotFoundError(
                    f"Saved Games folder lookup failed (HRESULT {hresult & 0xFFFFFFFF:#010x})."
                )
            return Path(result.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(result)
