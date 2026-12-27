class ThreatState(StrictModel):
    radar_lock: bool = False
    missile_launch: bool = False
    ir_threat: bool = False
    bearing_deg: float | None = None
    bearing_frame: Literal["relative", "compass"] = "relative"
    emitters: int = 0
    chaff_count: int | None = None
    flare_count: int | None = None
    active_station: str = ""
