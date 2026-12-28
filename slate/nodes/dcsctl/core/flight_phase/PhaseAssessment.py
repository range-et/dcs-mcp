class PhaseAssessment(StrictModel):
    phase: FlightPhase = "offline"
    under_threat: bool = False
    carrier_present: bool = False
    bandit_wvr: bool = False
    bandit_bvr: bool = False
    summary: str = ""
    guidance: str = ""
