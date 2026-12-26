def __init__(self) -> None:
    self._lock = threading.Lock()
    self._frames: deque[bytes] = deque(maxlen=CAPTURE_QUEUE_FRAMES)
    self._stream: Any = None
