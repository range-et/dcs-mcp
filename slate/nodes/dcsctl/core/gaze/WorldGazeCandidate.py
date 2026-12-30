class WorldGazeCandidate(StrictModel):
    name: str
    unit_type: str = ""
    category: GazeCategory = "air"
    coalition: GazeCoalition = "unknown"
    range_nm: float = 0.0
    look_deg: float = 0.0
    alt_ft: float | None = None
    aspect: str = ""
    speed_kt: float | None = None
    obj_id: str = ""
