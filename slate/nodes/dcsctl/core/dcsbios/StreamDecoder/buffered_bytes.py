@property
def buffered_bytes(self) -> int:
    return len(self._buffer) + len(self._frame)
