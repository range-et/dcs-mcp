class Capability(StrictModel):
    id: str
    status: CapabilityStatus
    platforms: tuple[str, ...]
    phase: int
    summary: str
