def __init__(self, on_rms: Callable[[float], None] | None = None) -> None:
    self._lock = threading.Lock()
    self._frames: deque[bytes] = deque(maxlen=CAPTURE_QUEUE_FRAMES)
    self._recent: deque[bytes] = deque(maxlen=50)
    self._stream: Any = None
    self._on_rms = on_rms
