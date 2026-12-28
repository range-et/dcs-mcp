class RouteDecision(StrictModel):
    target: RouteTarget
    local_mode: LocalMode = "none"
    reason: str
    power_mode: str = ""
    shortcut_hint: str = ""
    allowed_tools: tuple[str, ...] = ()
