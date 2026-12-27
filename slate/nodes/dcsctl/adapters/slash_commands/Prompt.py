@dataclass
class Prompt:
    aircraft: str
    session: str
    tools: tuple[Tool, ...]
    expires: float
    value: bool = False
    user_text: str = ""
