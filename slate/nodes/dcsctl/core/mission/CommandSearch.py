class CommandSearch(StrictModel):
    query: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0, le=20000)
