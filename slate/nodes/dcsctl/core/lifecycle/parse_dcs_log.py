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
