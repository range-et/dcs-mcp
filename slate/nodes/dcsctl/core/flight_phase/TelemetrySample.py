class TelemetrySample(StrictModel):
    timestamp_s: float
    context: FlightContext
    threat: ThreatState
    pitch_deg: float | None = None
    bank_deg: float | None = None
    nearest_bandit_nm: float | None = None
    nearest_bandit_brg: int | None = None
    nearest_bandit_alt_ft: int | None = None
    cockpit_alerts: tuple[str, ...] = ()
