class CoachStep(StrictModel):
    """One interactive step in a click-to-proceed 3D cockpit coaching session."""

    step_index: int
    title: str
    instruction: str
    control_query: str = ""
    bios_field: str = ""
    bios_target: str = ""
    flight_check: str = ""
    keybind: str = ""
