class CoachSession(StrictModel):
    """Active state of an interactive or auto-executable cockpit checklist session."""

    procedure_id: str
    title: str
    aircraft: str
    session: str = ""
    sim: str = "dcs"
    mode: Literal["coach", "auto"] = "coach"
    exit_criteria: str = ""
    steps: tuple[CoachStep, ...] = ()
    current_index: int = 0
    completed: bool = False
