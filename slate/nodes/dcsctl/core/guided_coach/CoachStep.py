class CoachStep(StrictModel):
    """One interactive/executable step in a unified cockpit checklist (coach or auto mode)."""

    step_index: int
    title: str
    instruction: str
    control_query: str = ""
    command_query: str = ""
    command_value: str = ""
    repeat_count: int = 1
    bios_field: str = ""
    bios_target: str = ""
    flight_check: str = ""
    keybind: str = ""
    optional: bool = False
