class WorkflowStep(StrictModel):
    phase: str
    instruction: str
    control_queries: tuple[str, ...] = ()
    telemetry_checks: tuple[str, ...] = ()
