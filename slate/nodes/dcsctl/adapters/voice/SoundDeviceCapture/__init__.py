def __init__(self) -> None:
    self._lock = threading.Lock()
    self._buffer = bytearray()
    self._stream: Any = None
