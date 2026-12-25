@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int
