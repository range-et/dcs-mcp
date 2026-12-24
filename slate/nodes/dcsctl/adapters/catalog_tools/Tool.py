@dataclass(frozen=True)
class Tool:
    source: Literal["native", "axis", "bios", "jester"]
    identifier: str
    interface: str
    label: str
    category: str
    value_schema: str = ""
    fixed: str | int | None = None
    unavailable: str = ""
    alias: str = ""
