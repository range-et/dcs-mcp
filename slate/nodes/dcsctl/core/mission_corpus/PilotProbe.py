class PilotProbe(StrictModel):
    tier: Literal["simple", "complex", "weird"]
    spoken_text: str
    expected_intent: str
