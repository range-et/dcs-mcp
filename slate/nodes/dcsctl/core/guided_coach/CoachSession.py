class CoachSession(StrictModel):
    """Active state of an interactive one-switch-at-a-time cockpit coaching checklist."""

    procedure_id: str
    title: str
    aircraft: str
    session: str = ""
    steps: tuple[CoachStep, ...] = ()
    current_index: int = 0
    completed: bool = False
