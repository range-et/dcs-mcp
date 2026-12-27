class EngineAssistProfile(StrictModel):
    cooldown_s: float = 12.0
    coolant_warn_c: float = 115.0
    oil_warn_c: float = 85.0
    high_aoa_deg: float = 18.0
    slow_ias_kt: float = 180.0
    bingo_fuel: float = 400.0
    auto_radiators: bool = True
