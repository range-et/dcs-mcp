class MissionWait(StrictModel):
    seconds: float = Field(gt=0, le=15)
