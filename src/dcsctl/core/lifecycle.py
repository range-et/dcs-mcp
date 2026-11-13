# SPDX-License-Identifier: GPL-3.0-or-later
"""Classify a DCS session from its ``dcs.log`` lines and the bridge hook's status file.

Markers were observed in DCS 2.9.30.28738 logs; other versions may differ.
"""

import re
from collections.abc import Iterable
from enum import StrEnum

from dcsctl.core.models import StrictModel


class Phase(StrEnum):
    NOT_STARTED = "not_started"
    STARTING = "starting"  # process logged its command line; GUI not ready yet
    LAUNCHER = "launcher"  # started without --no-launcher; the built-in launcher shows first
    MENU = "menu"  # GUI hooks loaded, no mission
    LOADING = "loading"  # loadMission seen, control not yet passed to the player
    IN_MISSION = "in_mission"  # "Control passed to the player"
    EXITED = "exited"  # "=== Log closed."


class LogState(StrictModel):
    phase: Phase
    command_line: str | None = None
    logged_in: bool = False
    mission_path: str | None = None
    player_aircraft: str | None = None


_COMMAND = re.compile(r"APP \(Main\): Command line: (.*)$")
_LOAD = re.compile(r"Dispatcher \(Main\): loadMission (?!Done)(.+)$")
_PLAYER = re.compile(r"MissionSpawn:spawnLocalPlayer \d+,(.+)$")
_HOOKS_LOADED = re.compile(r"APP \(Main\): Loaded .*\\Scripts\\Hooks\\")


def parse_dcs_log(lines: Iterable[str]) -> LogState:
    """The latest session state in one ``dcs.log`` (DCS rewrites the file per process start)."""
    phase = Phase.NOT_STARTED
    command: str | None = None
    logged_in = False
    mission: str | None = None
    aircraft: str | None = None
    for raw in lines:
        line = raw.rstrip()
        if m := _COMMAND.search(line):
            command = m.group(1).strip()
            # The launcher relaunches DCS with --restarted once the user presses Play.
            past_launcher = "--no-launcher" in command or "--restarted" in command
            phase = Phase.STARTING if past_launcher else Phase.LAUNCHER
            logged_in, mission, aircraft = False, None, None
        elif "ASYNCNET" in line and "Login success." in line:
            logged_in = True
        elif _HOOKS_LOADED.search(line) and phase in (Phase.STARTING, Phase.LAUNCHER):
            phase = Phase.MENU
        elif m := _LOAD.search(line):
            phase, mission, aircraft = Phase.LOADING, m.group(1).strip(), None
        elif m := _PLAYER.search(line):
            aircraft = m.group(1).strip()
        elif "loadMission Done: Control passed to the player" in line:
            phase = Phase.IN_MISSION
        elif "Dispatcher (Main): Stop" in line and phase is Phase.IN_MISSION:
            phase = Phase.MENU
        elif line.startswith("=== Log closed."):
            phase = Phase.EXITED
    return LogState(
        phase=phase,
        command_line=command,
        logged_in=logged_in,
        mission_path=mission,
        player_aircraft=aircraft,
    )


def parse_bridge_status(text: str) -> dict[str, str]:
    """``key=value`` lines written by the bridge hook; malformed lines are ignored."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            result[key.strip()] = value.strip()
    return result
