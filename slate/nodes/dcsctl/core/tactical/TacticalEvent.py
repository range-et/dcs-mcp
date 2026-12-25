class TacticalEvent(StrictModel):
    event_id: int
    kind: str
    model_time_s: float
    initiator: str
    target: str
    weapon: str
