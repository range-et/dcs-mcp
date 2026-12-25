@dataclass(frozen=True)
class PendingConfirmation:
    command_id: str
    aircraft: str
    session: str
    label: str
    value: Any
    expires_at: float
