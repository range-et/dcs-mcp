# SPDX-License-Identifier: GPL-3.0-or-later
"""Session classification from dcs.log, using line shapes observed in DCS 2.9.30.28738."""

from dcsctl.core.lifecycle import Phase, parse_bridge_status, parse_dcs_log

T = "2026-11-13 06:16:39.119 INFO    "
DCS_ROOT = r"C:\Program Files\Eagle Dynamics\DCS World"
MIZ = DCS_ROOT + r"\Mods\aircraft\F-15C\Missions\QuickStart\F-15C - Syria - Free Flight.miz"
EXE = DCS_ROOT + r"\bin-mt\DCS.exe"
HOOK = T + r"APP (Main): Loaded C:\Users\u\Saved Games\DCS\Scripts\Hooks\dcsctl-hook.lua"


def test_direct_mission_launch_reaches_mission_with_aircraft() -> None:
    lines = [
        T + f'APP (Main): Command line: "{EXE}" --no-launcher "{MIZ}"',
        T + "ASYNCNET (32560): Login success.",
        HOOK,
        T + f"Dispatcher (Main): loadMission {MIZ}",
        T + "APP (Main): MissionSpawn:spawnLocalPlayer 1,F-15C",
    ]
    loading = parse_dcs_log(lines)
    assert loading.phase is Phase.LOADING
    assert loading.logged_in
    assert loading.mission_path == MIZ
    done = parse_dcs_log(
        [*lines, T + "Dispatcher (Main): loadMission Done: Control passed to the player"]
    )
    assert done.phase is Phase.IN_MISSION
    # "loadMission Done" must not be mistaken for a new mission path.
    assert done.mission_path == MIZ
    assert done.player_aircraft == "F-15C"


def test_launcher_run_then_restart_reaches_menu() -> None:
    launcher = [T + f'APP (Main): Command line: "{EXE}" ', HOOK]
    assert parse_dcs_log(launcher[:1]).phase is Phase.LAUNCHER
    restarted = T + f'APP (Main): Command line: "{EXE}" --restarted'
    assert parse_dcs_log([restarted]).phase is Phase.STARTING
    assert parse_dcs_log([restarted, HOOK]).phase is Phase.MENU


def test_mission_stop_returns_to_menu_and_log_close_is_exit() -> None:
    lines = [
        T + 'APP (Main): Command line: "DCS.exe" --no-launcher',
        HOOK,
        T + "Dispatcher (Main): loadMission C:\\Temp\\DCS\\tempMission.miz",
        T + "Dispatcher (Main): loadMission Done: Control passed to the player",
        T + "Dispatcher (Main): Stop",
    ]
    assert parse_dcs_log(lines).phase is Phase.MENU
    # A mission-start "Dispatcher (Main): Start" or a Stop while loading changes nothing.
    assert parse_dcs_log([*lines[:3], T + "Dispatcher (Main): Stop"]).phase is Phase.LOADING
    assert parse_dcs_log([*lines, "=== Log closed."]).phase is Phase.EXITED


def test_new_command_line_resets_previous_session_details() -> None:
    first = [
        T + 'APP (Main): Command line: "DCS.exe" --no-launcher',
        T + "ASYNCNET (1): Login success.",
        T + "APP (Main): MissionSpawn:spawnLocalPlayer 1,F-14BU",
    ]
    state = parse_dcs_log([*first, T + 'APP (Main): Command line: "DCS.exe" --no-launcher'])
    assert state.phase is Phase.STARTING
    assert (state.logged_in, state.player_aircraft, state.mission_path) == (False, None, None)


def test_empty_log_is_not_started() -> None:
    state = parse_dcs_log([])
    assert state.phase is Phase.NOT_STARTED
    assert (state.command_line, state.logged_in, state.mission_path, state.player_aircraft) == (
        None,
        False,
        None,
        None,
    )


def test_unrelated_lines_do_not_advance_startup_or_login() -> None:
    command = '"DCS.exe" --no-launcher'
    lines = [T + "APP (Main): Command line: " + command + "  \n"]
    for unrelated in ["ASYNCNET waiting", "Other Login success.", " === Log closed."]:
        state = parse_dcs_log([*lines, unrelated])
        assert state.phase is Phase.STARTING
        assert state.command_line == command
        assert state.logged_in is False
    assert parse_dcs_log([HOOK]).phase is Phase.NOT_STARTED


def test_bridge_status_keeps_values_after_first_equals_and_skips_junk() -> None:
    text = "seq=7\nphase=simulation\nlast=play failed: a=b\n\nno separator\n=orphan\n"
    assert parse_bridge_status(text) == {
        "seq": "7",
        "phase": "simulation",
        "last": "play failed: a=b",
    }
