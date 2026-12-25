class BiosControl(StrictModel):
    identifier: str = Field(pattern=r"^[A-Za-z0-9_]+$", max_length=200)
    module: str
    category: str
    description: str
    control_type: str = Field(default="", max_length=100)
    outputs: tuple[BiosOutput, ...]
    inputs: tuple[BiosInput, ...]
