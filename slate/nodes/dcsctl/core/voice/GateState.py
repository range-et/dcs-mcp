class GateState(StrictModel):
    """Speech gate: tracked background level and the current phrase's frame counts."""

    floor: float = 60.0
    active: bool = False
    speech: int = 0
    silence: int = 0
    frames: int = 0
