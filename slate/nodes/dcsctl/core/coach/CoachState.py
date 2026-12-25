class CoachState(StrictModel):
    workflow_id: str
    aircraft_family: str
    mode: CoachMode = "coach"
    step_index: int = 0
    total_steps: int = 0
    active_highlight: str = ""
    completed: bool = False
