class TacticalSnapshot(StrictModel):
    session: str
    model_time_s: float
    own_coalition: int = 2
    contacts: tuple[TacticalContact, ...] = ()
    airbases: tuple[TacticalAirbase, ...] = ()
    events: tuple[TacticalEvent, ...] = ()
