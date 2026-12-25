class TacticalContact(StrictModel):
    name: str
    type_name: str
    coalition: int
    x: float
    y: float
    z: float
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
