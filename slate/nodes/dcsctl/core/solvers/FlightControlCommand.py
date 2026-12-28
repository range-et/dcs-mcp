class FlightControlCommand(StrictModel):
    roll_cmd: float = 0.0
    pitch_cmd: float = 0.0
    throttle_cmd: float = 0.7
    airbrake: bool = False
    desired_heading_deg: float = 0.0
    desired_bank_deg: float = 0.0
    desired_pitch_deg: float = 0.0
    distance_nm: float = 0.0
    arrived: bool = False
    mode: SolverMode = "navigate"
    reason: str = ""
