class SwitchGazeTarget(StrictModel):
    connector: str
    device_id: int
    command_id: int
    hint: str
    kind: SwitchKind = "switch"
    cx: float = 0.0
    cy: float = 0.0
    cz: float = 0.0
    look_deg: float = 0.0
    screen_x: float = 0.0
    screen_y: float = 0.0
