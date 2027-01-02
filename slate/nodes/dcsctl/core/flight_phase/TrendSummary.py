class TrendSummary(StrictModel):
    window_s: float = 0.0
    sample_count: int = 0
    ias_delta_kt: float | None = None
    agl_delta_ft: float | None = None
    pitch_delta_deg: float | None = None
    pitch_deg: float | None = None
    bandit_range_delta_nm: float | None = None
    recent_threat_s: float | None = None
    envelope_warning: str = ""
