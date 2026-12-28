class PidState(StrictModel):
    heading_i: float = 0.0
    alt_i: float = 0.0
    prev_heading_err: float = 0.0
    prev_alt_err: float = 0.0
    prev_bank_deg: float = 0.0
    prev_pitch_deg: float = 0.0
    has_prev: bool = False
    dodge_active: bool = False
    dodge_heading_deg: float = 0.0
    last_dispense_s: float = -1e9
