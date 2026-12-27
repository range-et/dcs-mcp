# SPDX-License-Identifier: GPL-3.0-or-later
"""Modular optional simulator plugin protocol shared by DCS, Falcon BMS, and Nuclear Option."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from dcsctl.core.assists import CmsActionKind, FlightContext, SimId, ThreatState
from dcsctl.core.control_index import ControlEntry
from dcsctl.core.env_config import parse_steam_library_paths
from dcsctl.core.errors import InvalidInputError

SIM_ENV_VARS: dict[SimId, str] = {
    "dcs": "DCS_INSTALL_DIR",
    "bms": "FALCON_BMS_DIR",
    "nuclear_option": "NUCLEAR_OPTION_DIR",
}

# Generic OS-standard fallback candidates; machine-specific drives live in `.env` or Registry/Steam.
SIM_INSTALL_SPECS: dict[SimId, tuple[tuple[str, str], ...]] = {
    "bms": (
        (r"C:\Falcon BMS 4.38", "User/Config"),
        (r"C:\Program Files\Falcon BMS 4.38", "User/Config"),
        (r"C:\Falcon BMS 4.37", "User/Config"),
    ),
    "nuclear_option": (
        (r"C:\Program Files (x86)\Steam\steamapps\common\Nuclear Option", "NuclearOption.exe"),
        (r"C:\Program Files\Steam\steamapps\common\Nuclear Option", "NuclearOption.exe"),
    ),
}

_DEFAULT_SIM_INSTALL_SPECS = SIM_INSTALL_SPECS


def _os_sim_candidates(sim_id: SimId) -> list[Path]:  # pragma: no cover - live OS registry/Steam
    found: list[Path] = []
    if sys.platform == "win32":
        import winreg  # noqa: PLC0415

        if sim_id == "bms":
            for sub in (
                r"SOFTWARE\WOW6432Node\Benchmark Sims\Falcon BMS 4.38",
                r"SOFTWARE\Benchmark Sims\Falcon BMS 4.38",
                r"SOFTWARE\WOW6432Node\Benchmark Sims\Falcon BMS 4.37",
            ):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub) as key:
                        base = str(winreg.QueryValueEx(key, "baseDir")[0]).strip()
                        if base:
                            found.append(Path(base))
                except OSError:
                    continue
        elif sim_id == "nuclear_option":
            vdf_candidates: list[Path] = [
                Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf"),
                Path(r"C:\Program Files\Steam\steamapps\libraryfolders.vdf"),
            ]
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                    steam_root = str(winreg.QueryValueEx(key, "SteamPath")[0]).strip()
                    if steam_root:
                        vdf_candidates.insert(
                            0, Path(steam_root) / "steamapps" / "libraryfolders.vdf"
                        )
            except OSError:
                pass
            for vdf in vdf_candidates:
                if vdf.is_file():
                    try:
                        libs = parse_steam_library_paths(
                            vdf.read_text(encoding="utf-8", errors="replace")
                        )
                    except OSError:
                        continue
                    for lib in libs:
                        found.append(lib / "steamapps" / "common" / "Nuclear Option")
    return found


def discover_sim_install(
    sim_id: SimId,
    *,
    specs: dict[SimId, tuple[tuple[str, str], ...]] | None = None,
    search_dirs: Sequence[Path] | None = None,
) -> Path | None:
    """Resolve an optional simulator install directory from env, OS discovery, or defaults."""
    active_specs = _DEFAULT_SIM_INSTALL_SPECS if specs is None else specs
    entries = active_specs.get(sim_id, ())
    if not entries:
        return None
    marker = entries[0][1]
    candidates: list[tuple[Path, str]] = []
    if search_dirs is not None:
        candidates = [(candidate, marker) for candidate in search_dirs]
    else:
        if active_specs is _DEFAULT_SIM_INSTALL_SPECS:
            env_path = os.environ.get(SIM_ENV_VARS[sim_id], "").strip()
            if env_path:
                candidates.append((Path(env_path), marker))
            candidates.extend((os_cand, marker) for os_cand in _os_sim_candidates(sim_id))
        candidates.extend((Path(cand), cand_marker) for cand, cand_marker in entries)
    return next((root for root, mk in candidates if (root / mk).exists()), None)


def guard_singleplayer_unpaused(
    state: tuple[FlightContext, ThreatState] | None, sim_label: str
) -> None:
    """Reject cockpit actuation when flight state is absent, multiplayer, or paused."""
    if state is None:
        raise InvalidInputError(f"Blocked: {sim_label} single-player flight state unavailable.")
    ctx = state[0]
    if ctx.multiplayer:
        raise InvalidInputError(f"Blocked in {sim_label} multiplayer.")
    if ctx.paused:
        raise InvalidInputError(f"Blocked while {sim_label} is paused.")


def strip_sim_prefix(raw: str, sim_id: SimId) -> str:
    """Strip an optional '<sim_id>:' namespace prefix from a control identifier."""
    key = raw.strip()
    prefix = f"{sim_id}:"
    if key.lower().startswith(prefix):
        return key[len(prefix) :].strip()
    return key


class SimPlugin(Protocol):
    """Minimal pluggable simulator adapter boundary (lazy-loaded only when enabled)."""

    sim_id: SimId
    display_name: str

    def detect_install(self) -> Path | None: ...

    def is_running(self) -> bool: ...

    def read_state(self) -> tuple[FlightContext, ThreatState] | None: ...

    def list_controls(
        self, query: str = "", limit: int = 25, *, allow_destructive: bool = False
    ) -> list[ControlEntry]: ...

    def execute_control(self, name: str, *, allow_destructive: bool = False) -> str: ...

    def dispense_cms(self, action: CmsActionKind, threat: ThreatState) -> str: ...
