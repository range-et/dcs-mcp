class Kinematics3D(StrictModel):
    x_m: float = 0.0
    z_m: float = 0.0
    altitude_msl_ft: float = 0.0
    altitude_agl_ft: float | None = None
    heading_deg: float = 0.0
    pitch_deg: float = 0.0
    bank_deg: float = 0.0
    ias_kt: float = 250.0
    vertical_speed_fpm: float = 0.0
    aoa_deg: float = 0.0
    airborne: bool = True
