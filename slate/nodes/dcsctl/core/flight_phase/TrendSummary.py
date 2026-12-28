class TrendSummary(StrictModel):
    window_s: float = 0.0
    sample_count: int = 0
    ias_delta_kt: float = 0.0
    agl_delta_ft: float = 0.0
    pitch_delta_deg: float = 0.0
    pitch_deg: float | None = None
    recent_threat_s: float | None = None
    envelope_warning: str = ""
