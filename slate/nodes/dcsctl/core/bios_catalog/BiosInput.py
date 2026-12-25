class BiosInput(StrictModel):
    interface: str = Field(max_length=100)
    max_value: int | None = Field(default=None, ge=0, le=65535)
    argument: str | None = Field(default=None, max_length=100)
