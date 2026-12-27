class DebugDelta(StrictModel):
    tier: str
    expected_intent: str
    spoken_text: str
    heard_transcript: str
    wake_command: str
    joker_reply: str
    dcs_last_after: str
    telemetry_changed: tuple[str, ...] = ()
    asr_drift: bool = False
    matched_expectation: bool = False
    delta_reason: str = ""
