class BiosOutput(StrictModel):
    type: Literal["integer", "string"]
    address: int = Field(ge=0, le=65535)
    mask: int = Field(default=65535, ge=0, le=65535)
    shift_by: int = Field(default=0, ge=0, le=15)
    max_length: int = Field(default=2, ge=1, le=4096)
    suffix: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=1000)
    max_value: int | None = Field(default=None, ge=0, le=65535)
