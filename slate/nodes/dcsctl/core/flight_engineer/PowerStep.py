class PowerStep(StrictModel):
    control_query: str
    value: int | float | str | None = None
    note: str = ""
