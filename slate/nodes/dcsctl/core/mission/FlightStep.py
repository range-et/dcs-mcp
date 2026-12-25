class FlightStep(StrictModel):
    aircraft: str = Field(min_length=1, max_length=50)
    session: str = Field(min_length=1, max_length=100)
    axes: list[FlightAxis] = Field(default_factory=list, max_length=4)
    seconds: float = Field(gt=0, le=10, allow_inf_nan=False)
    rationale: str = Field(
        default="",
        max_length=1000,
        description="Brief expected effect and observation motivating this step.",
    )
