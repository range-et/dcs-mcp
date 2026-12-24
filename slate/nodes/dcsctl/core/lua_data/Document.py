@dataclass(frozen=True)
class Document:
    source: str
    value: dict[str | int, LuaValue]
    spans: dict[DataPath, tuple[int, int]]
    members: dict[DataPath, tuple[int, int, tuple[int, int] | None]]
    implicit_tables: frozenset[DataPath]
