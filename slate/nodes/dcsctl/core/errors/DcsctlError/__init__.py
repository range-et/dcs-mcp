def __init__(self, message: str, details: Sequence[str] = ()) -> None:
    super().__init__(message)
    self.message = message
    self.details = tuple(details)
