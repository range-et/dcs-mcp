class LogState(StrictModel):
    phase: Phase
    command_line: str | None = None
    logged_in: bool = False
    mission_path: str | None = None
    player_aircraft: str | None = None
