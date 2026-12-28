class TacticalSnapshot(StrictModel):
    session: str
    model_time_s: float
    own_coalition: int = 2
    player_name: str = ""
    bullseye_x: float | None = None
    bullseye_z: float | None = None
    mission_brief: str = ""
    waypoints: tuple[TacticalWaypoint, ...] = ()
    contacts: tuple[TacticalContact, ...] = ()
    airbases: tuple[TacticalAirbase, ...] = ()
    events: tuple[TacticalEvent, ...] = ()
