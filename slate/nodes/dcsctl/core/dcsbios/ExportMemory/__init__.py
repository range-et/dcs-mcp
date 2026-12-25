def __init__(self) -> None:
    self._data = bytearray(MEMORY_SIZE)
    self._seen = bytearray(MEMORY_SIZE)
    self._updated: list[float | None] = [None] * MEMORY_SIZE
    self.last_frame_at: float | None = None
