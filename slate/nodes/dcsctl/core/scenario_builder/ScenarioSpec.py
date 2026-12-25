class ScenarioSpec(StrictModel):
    aircraft: str
    airfield: Literal["vaziani", "batumi", "kobuleti"] = "vaziani"
    start_mode: Literal["cold", "hot", "runway", "airborne"] = "cold"
    time_of_day: Literal["dawn", "morning", "noon", "sunset", "night"] = "sunset"
    bandit_aircraft: str = ""
    bandit_count: int = Field(default=1, ge=1, le=4)
    bandit_distance_nm: float = Field(default=35.0, ge=5.0, le=120.0)
    bandit_altitude_ft: float = Field(default=18000.0, ge=1000.0, le=45000.0)
    include_awacs: bool = True
    include_tanker: bool = False
