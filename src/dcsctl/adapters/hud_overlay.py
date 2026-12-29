# SPDX-License-Identifier: GPL-3.0-or-later
"""Universal always-on-top click-through HUD overlay + multi-sim HUD wire fan-out.

Renders a persistent listening/ready/thinking/speaking status pill and an adaptive
word-wrapped response banner across DCS World, Nuclear Option, and Falcon BMS without
stealing window focus or mouse input, and mirrors wire files to DCS and Nuclear Option
native exclusive-fullscreen renderers.
"""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from dcsctl.adapters.dcs_paths import local_data_dir
from dcsctl.adapters.ui_tokens import FONT, THEMES
from dcsctl.core.hud_banner import HudTone, compact_hud_text, format_hud_wire

MONAD_DARK = THEMES["dark"]
_PERSISTENT_HISTORY: dict[Path, list[tuple[str, str]]] = {}

_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TOOLWINDOW = 0x00000080

_TONE_COLOR: dict[HudTone, str] = {
    "listening": MONAD_DARK["strata-warning"],
    "thinking": MONAD_DARK["strata-info"],
    "ok": MONAD_DARK["strata-success"],
    "warn": MONAD_DARK["strata-warning"],
    "error": MONAD_DARK["strata-error-text"],
}

_ROLE_COLOR: dict[str, str] = {
    "pilot": MONAD_DARK["strata-info-text"],
    "cmd": MONAD_DARK["strata-warning-text"],
    "joker": MONAD_DARK["strata-success-text"],
    "alert": MONAD_DARK["strata-error-text"],
    "info": MONAD_DARK["strata-end-text"],
}


def classify_hud_role(tone: HudTone, title: str, body: str) -> str:
    """Map HUD event tone/title/body to a semantic color role (pilot, cmd, joker, alert, info)."""
    t_low = title.lower()
    b_low = body.lower()
    if (
        tone == "error"
        or any(k in t_low for k in ("cms", "alert", "block", "warn"))
        or any(k in b_low for k in ("missile launch", "spiked"))
    ):
        return "alert"
    if t_low in {"you", "pilot", "mic"} or any(k in t_low for k in ("heard", "voice")):
        return "pilot"
    if any(k in t_low for k in ("cmd", "exec", "coach", "box")) or any(
        k in b_low for k in ("[cmd]", "boxed ")
    ):
        return "cmd"
    if tone in {"thinking", "listening"}:
        return "info"
    if tone == "warn":
        return "alert"
    return "joker"


def nuclear_option_hud_dir() -> Path:
    """Return %LOCALAPPDATA%/dcsctl/nuclear_option for Nuclear Option's native OnGUI HUD."""
    return local_data_dir("nuclear_option")


def format_status_wire(tone: HudTone, status_text: str, timestamp_s: int | None = None) -> str:
    """Serialize compact wire payload for persistent status pills (optional 3rd-line epoch heartbeat)."""
    clean = compact_hud_text(status_text, 96)
    if timestamp_s is not None:
        return f"{tone}\n{clean}\n{int(timestamp_s)}"
    return f"{tone}\n{clean}"


def _update_history_file(folder: Path, banner_wire: str) -> None:
    """Atomically mirror persistent HUD entries into hud-history.txt so rapid writes never drop."""
    parts = banner_wire.split("\n", 4)
    if len(parts) < 5:
        return
    bid, ttl_raw, tone, title, body = parts
    try:
        ttl = int(ttl_raw)
    except ValueError:
        return
    key = folder.resolve()
    if ttl <= 0:
        _PERSISTENT_HISTORY.pop(key, None)
        (folder / "hud-history.txt").unlink(missing_ok=True)
        return
    if ttl < 120 or not body.strip():
        return
    entry = "\t".join(
        part.replace("\t", " ").replace("\r", " ").replace("\n", " ")
        for part in (bid, tone, title or "JOKER", body)
    )
    ring = _PERSISTENT_HISTORY.setdefault(key, [])
    if not ring or ring[-1][0] != bid:
        ring.append((bid, entry))
        del ring[:-6]
    tmp_h = folder / "hud-history.tmp"
    tmp_h.write_text("\n".join(item for _, item in ring) + "\n", encoding="utf-8", newline="\n")
    tmp_h.replace(folder / "hud-history.txt")


def append_hud_history(folders: tuple[Path, ...], banner_wire: str) -> None:
    """Record a persistent HUD entry into hud-history.txt without overwriting hud-banner.txt."""
    for folder in folders:
        with contextlib.suppress(OSError):
            folder.mkdir(parents=True, exist_ok=True)
            _update_history_file(folder, banner_wire)


def write_hud_files(
    folders: tuple[Path, ...],
    *,
    banner_wire: str | None = None,
    status_wire: str | None = None,
) -> bool:
    """Atomically fan out hud-banner.txt and/or hud-status.txt; return True if all wrote cleanly."""
    all_ok = True
    for folder in folders:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if banner_wire is not None:
                _update_history_file(folder, banner_wire)
                tmp_b = folder / "hud-banner.tmp"
                tmp_b.write_text(banner_wire, encoding="utf-8", newline="\n")
                tmp_b.replace(folder / "hud-banner.txt")
            if status_wire is not None:
                tmp_s = folder / "hud-status.tmp"
                tmp_s.write_text(status_wire, encoding="utf-8", newline="\n")
                tmp_s.replace(folder / "hud-status.txt")
        except OSError:
            all_ok = False
    return all_ok


def clear_hud_files(folders: tuple[Path, ...], clear_id: str) -> None:
    """Clear native DCS/Nuclear Option HUD banner and remove status pill cleanly on exit."""
    wire = build_hud_banner_wire(clear_id, 0, "ok", "JOKER", "")
    for folder in folders:
        with contextlib.suppress(OSError):
            if folder.is_dir():
                _PERSISTENT_HISTORY.pop(folder.resolve(), None)
                (folder / "hud-history.txt").unlink(missing_ok=True)
                tmp_b = folder / "hud-banner.tmp"
                tmp_b.write_text(wire, encoding="utf-8", newline="\n")
                tmp_b.replace(folder / "hud-banner.txt")
                (folder / "hud-status.txt").unlink(missing_ok=True)


def _make_clickthrough_win32(win: tk.Toplevel) -> None:  # pragma: no cover - Windows HWND API
    platform: str = sys.platform
    if platform != "win32":
        return
    with contextlib.suppress(Exception):
        from ctypes import wintypes  # noqa: PLC0415

        win.update_idletasks()
        hwnd = int(win.winfo_id())
        win_dll = getattr(ctypes, "WinDLL", None)
        if win_dll is None:
            return
        user32 = win_dll("user32", use_last_error=True)
        get_parent = user32.GetParent
        get_parent.argtypes = [wintypes.HWND]
        get_parent.restype = wintypes.HWND
        long_ptr = ctypes.c_ssize_t
        get_wl = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        get_wl.argtypes = [wintypes.HWND, ctypes.c_int]
        get_wl.restype = long_ptr
        set_wl = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        set_wl.argtypes = [wintypes.HWND, ctypes.c_int, long_ptr]
        set_wl.restype = long_ptr
        parent = get_parent(hwnd)
        target = parent if parent else hwnd
        style = int(get_wl(target, _GWL_EXSTYLE))
        set_wl(
            target,
            _GWL_EXSTYLE,
            style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW,
        )


class HudOverlay:
    """Always-on-top click-through Monad Dark status pill + adaptive wrapping banner."""

    def __init__(self, master: tk.Misc, *, enabled: bool = True) -> None:
        self._master = master
        self._enabled = enabled
        self._win: tk.Toplevel | None = None
        self._pill_var = tk.StringVar(value="● JOKER READY")
        self._title_var = tk.StringVar(value="")
        self._body_var = tk.StringVar(value="")
        self._pill_lbl: ttk.Label | None = None
        self._banner_frame: ttk.Frame | None = None
        self._title_lbl: ttk.Label | None = None
        self._body_lbl: ttk.Label | None = None
        self._history: list[tuple[str, str]] = []
        self._row_lbls: list[ttk.Label] = []
        self._banner_expires_at = 0.0
        if enabled:
            self._ensure_window()

    def _ensure_window(self) -> None:
        if self._win is not None:
            return
        bg = MONAD_DARK["strata-bg"]
        layer = MONAD_DARK["strata-layer-01"]
        fg = MONAD_DARK["strata-text-primary"]
        win = tk.Toplevel(self._master)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        with contextlib.suppress(tk.TclError):
            win.attributes("-alpha", 0.88)
        win.configure(bg=bg)
        pill = ttk.Label(
            win,
            textvariable=self._pill_var,
            background=layer,
            foreground=MONAD_DARK["strata-success"],
            font=(FONT, 10, "bold"),
            padding=(12, 3),
        )
        pill.pack(anchor="n", pady=(0, 4))
        banner = ttk.Frame(win, padding=(12, 6))
        title = ttk.Label(
            banner,
            textvariable=self._title_var,
            background=bg,
            foreground=MONAD_DARK["strata-success"],
            font=(FONT, 10, "bold"),
            anchor="w",
            justify="left",
        )
        body = ttk.Label(
            banner,
            textvariable=self._body_var,
            background=bg,
            foreground=fg,
            font=(FONT, 10),
            anchor="w",
            justify="left",
            wraplength=860,
        )
        title.pack(fill="x")
        body.pack(fill="x", pady=(2, 0))
        rows: list[ttk.Label] = []
        for _ in range(6):
            row = ttk.Label(
                banner,
                text="",
                background=bg,
                foreground=fg,
                font=(FONT, 10),
                anchor="w",
                justify="left",
                wraplength=860,
            )
            rows.append(row)
        self._win = win
        self._pill_lbl = pill
        self._banner_frame = banner
        self._title_lbl = title
        self._body_lbl = body
        self._row_lbls = rows
        self._reposition()
        _make_clickthrough_win32(win)

    def _reposition(self) -> None:
        if self._win is None:
            return
        with contextlib.suppress(tk.TclError, TypeError):
            self._win.update_idletasks()
            sw = self._win.winfo_screenwidth()
            w = max(220, self._win.winfo_reqwidth())
            x = max(16, (sw - w) // 2)
            self._win.geometry(f"+{x}+12")

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.destroy()
        else:
            self._ensure_window()

    def set_status(self, tone: HudTone, text: str) -> None:
        self._pill_var.set(compact_hud_text(text, 96))
        if self._pill_lbl is not None:
            with contextlib.suppress(tk.TclError):
                self._pill_lbl.configure(
                    foreground=_TONE_COLOR.get(tone, MONAD_DARK["strata-success"])
                )
        if self._enabled:
            self._ensure_window()
            self._reposition()

    def _render_banner_widgets(self, persist: bool, role_fg: str) -> None:
        if self._title_lbl is None or self._body_lbl is None:
            return
        with contextlib.suppress(tk.TclError):
            self._title_lbl.configure(foreground=role_fg)
            show_rows = persist and bool(self._row_lbls)
            for idx, row_lbl in enumerate(self._row_lbls):
                if show_rows and idx < len(self._history):
                    r_role, r_text = self._history[idx]
                    row_lbl.configure(
                        text=r_text,
                        foreground=_ROLE_COLOR.get(r_role, MONAD_DARK["strata-text-primary"]),
                    )
                    if not row_lbl.winfo_ismapped():
                        row_lbl.pack(fill="x", pady=(1, 0))
                else:
                    row_lbl.configure(text="")
                    if row_lbl.winfo_ismapped():
                        row_lbl.pack_forget()
            if show_rows:
                self._body_lbl.pack_forget()
            else:
                self._body_lbl.configure(foreground=role_fg)
                if not self._body_lbl.winfo_ismapped():
                    self._body_lbl.pack(fill="x", pady=(2, 0))

    def show_banner(self, tone: HudTone, title: str, body: str, ttl_s: int = 18) -> None:
        clean_body = compact_hud_text(body)
        if ttl_s <= 0 or not clean_body:
            self.clear_banner()
            return
        clean_title = compact_hud_text(title, 48) or "JOKER"
        role = classify_hud_role(tone, clean_title, clean_body)
        role_fg = _ROLE_COLOR.get(role, MONAD_DARK["strata-text-primary"])
        persist = int(ttl_s) >= 120
        self._title_var.set(clean_title)
        self._body_var.set(clean_body)
        if persist:
            self._history.append((role, f"{clean_title}: {clean_body}"))
            self._history = self._history[-6:]
            self._banner_expires_at = 0.0
        else:
            self._banner_expires_at = time.monotonic() + max(1, min(119, int(ttl_s)))
        if self._enabled:
            self._ensure_window()
            if self._banner_frame is not None:
                self._render_banner_widgets(persist, role_fg)
                if not self._banner_frame.winfo_ismapped():
                    with contextlib.suppress(tk.TclError):
                        self._banner_frame.pack(fill="x")
                self._reposition()

    def clear_banner(self) -> None:
        self._banner_expires_at = 0.0
        self._title_var.set("")
        self._body_var.set("")
        self._history.clear()
        for row_lbl in self._row_lbls:
            with contextlib.suppress(tk.TclError):
                if row_lbl.winfo_ismapped():
                    row_lbl.pack_forget()
        if self._banner_frame is not None and self._banner_frame.winfo_ismapped():
            with contextlib.suppress(tk.TclError):
                self._banner_frame.pack_forget()
            self._reposition()

    def tick(self, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        if self._banner_expires_at > 0.0 and ts >= self._banner_expires_at:
            if self._history:
                self._banner_expires_at = 0.0
                self._title_var.set("JOKER")
                if self._enabled:
                    self._render_banner_widgets(True, MONAD_DARK["strata-success-text"])
                    self._reposition()
            else:
                self.clear_banner()

    def destroy(self) -> None:
        win = self._win
        self._win = None
        self._pill_lbl = None
        self._banner_frame = None
        self._title_lbl = None
        self._body_lbl = None
        self._row_lbls = []
        self._history.clear()
        if win is not None:
            with contextlib.suppress(tk.TclError):
                win.destroy()


def build_hud_banner_wire(
    banner_id: str, ttl_seconds: int, tone: HudTone, title: str, body: str
) -> str:
    """Clamp TTL to 0..120 and return serialized 5-line HUD wire."""
    clamped = max(0, min(120, int(ttl_seconds)))
    return format_hud_wire(banner_id, clamped, tone, title, body)
