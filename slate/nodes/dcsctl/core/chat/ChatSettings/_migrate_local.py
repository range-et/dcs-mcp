@field_validator("local_interpreter", mode="before")
@classmethod
def _migrate_local(cls, value: object) -> object:
    if value == "needle":
        return "none"
    return value
