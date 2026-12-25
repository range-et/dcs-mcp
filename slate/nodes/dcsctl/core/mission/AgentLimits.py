class AgentLimits(StrictModel):
    max_steps: int = Field(default=250, ge=1, le=2000)
    max_seconds: float = Field(default=1800, gt=0, le=7200)
    max_response_tokens: int = Field(default=4096, ge=512, le=16000)
    reasoning_effort: Literal["none", "low", "medium", "high"] | None = None
