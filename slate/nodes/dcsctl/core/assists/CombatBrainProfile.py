class CombatBrainProfile(StrictModel):
    launch_cooldown_s: float = DEFAULT_LAUNCH_COOLDOWN_S
    lock_cooldown_s: float = DEFAULT_LOCK_COOLDOWN_S
    bingo_floor: int = DEFAULT_BINGO_FLOOR
    min_airborne_agl_ft: float = MIN_AIRBORNE_AGL_FT
    min_dive_agl_ft: float = 1500.0
    auto_dispense: bool = True
    evasion_callouts: bool = True
