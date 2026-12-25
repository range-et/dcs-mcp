class WorkflowSpec(StrictModel):
    workflow_id: str
    aircraft_family: str
    title: str
    summary: str
    tags: tuple[str, ...] = ()
    tool_protocol: str
    steps: tuple[WorkflowStep, ...]
