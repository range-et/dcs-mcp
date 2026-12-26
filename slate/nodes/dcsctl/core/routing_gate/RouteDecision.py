class RouteDecision(StrictModel):
    target: RouteTarget
    local_mode: LocalMode = "none"
    reason: str
    power_mode: str = ""
    allowed_tools: tuple[str, ...] = ()
