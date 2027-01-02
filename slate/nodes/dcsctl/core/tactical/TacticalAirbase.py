class TacticalAirbase(StrictModel):
    name: str
    coalition: int
    x: float
    y: float
    z: float
    category: str = ""
