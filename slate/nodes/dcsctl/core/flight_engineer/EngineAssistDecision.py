class EngineAssistDecision(StrictModel):
    action: EngineActionKind = "none"
    callout: str = ""
    reason: str = ""
