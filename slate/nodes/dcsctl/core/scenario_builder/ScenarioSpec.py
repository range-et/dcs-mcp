class ScenarioSpec(StrictModel):
    aircraft: str
    airfield: Literal["vaziani", "batumi", "kobuleti"] = "vaziani"
    start_mode: Literal["cold", "hot", "runway", "airborne", "approach"] = "cold"
    time_of_day: Literal["dawn", "morning", "noon", "sunset", "dusk", "night"] = "sunset"
    weather: WeatherPreset = "clear"
    wind_dir_deg: int = Field(default=0, ge=0, lt=360)
    situation: SituationKind = "free_flight"
    use_carrier: bool = False
    weapons_mode: WeaponsMode = "default"
    seed: int | None = None
    bandit_aircraft: str = ""
    bandit_count: int = Field(default=1, ge=1, le=4)
    bandit_distance_nm: float = Field(default=35.0, ge=2.0, le=120.0)
    bandit_altitude_ft: float = Field(default=18000.0, ge=1000.0, le=45000.0)
    include_awacs: bool = True
    include_tanker: bool = False
    ground_target: GroundTargetKind = ""
    target_distance_nm: float = Field(default=12.0, ge=3.0, le=60.0)
    fuel_fraction: float = Field(default=1.0, ge=0.1, le=1.0)
