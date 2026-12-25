@field_validator("router", mode="before")
@classmethod
def _migrate_router(cls, value: object) -> object:
    if value in ("deterministic", "needle"):
        return "catalogue"
    return value
