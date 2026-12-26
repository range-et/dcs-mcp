class AssistDecision(StrictModel):
    action: CmsActionKind = "none"
    callout: str = ""
    reason: str = ""
    bingo_alert: str = ""
