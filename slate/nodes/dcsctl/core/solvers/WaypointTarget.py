class WaypointTarget(StrictModel):
    label: str = "WP"
    x_m: float = 0.0
    z_m: float = 0.0
    altitude_ft: float = 10000.0
    target_ias_kt: float = 350.0
    vx_mps: float = 0.0
    vz_mps: float = 0.0
    mode: SolverMode = "navigate"
    max_bank_deg: float = 45.0
