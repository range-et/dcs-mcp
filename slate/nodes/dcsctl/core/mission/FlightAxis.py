class FlightAxis(StrictModel):
    command_id: str = Field(pattern=r"^[a-f0-9]{20}$")
    value: float = Field(ge=-1, le=1, allow_inf_nan=False)
