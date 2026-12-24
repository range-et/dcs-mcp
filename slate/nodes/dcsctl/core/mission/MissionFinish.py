class MissionFinish(StrictModel):
    outcome: Literal["completed", "failed", "blocked"]
    summary: str = Field(min_length=1, max_length=2000)
