class MissionCommand(StrictModel):
    command_id: str = Field(pattern=r"^[a-f0-9]{20}$")
    value: JsonValue = None
    aircraft: str = Field(min_length=1, max_length=50)
    session: str = Field(min_length=1, max_length=100)
    rationale: str = Field(
        default="",
        max_length=1000,
        description="Brief expected effect and observation motivating this action.",
    )
