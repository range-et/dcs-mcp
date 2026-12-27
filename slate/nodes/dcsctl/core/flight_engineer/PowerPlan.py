class PowerPlan(StrictModel):
    aircraft: str
    mode: PowerMode
    steps: tuple[PowerStep, ...] = ()
    summary: str = ""
