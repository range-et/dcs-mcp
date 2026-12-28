def __init__(self, backend: SpeechBackend | None = None) -> None:
    self.backend: SpeechBackend = backend or WindowsSapiBackend()
    self._lock = threading.Lock()
    self._play_lock = threading.Lock()
    self._items: tuple[SpeechUtterance, ...] = ()
    self._gen: int = 0
    self.muted = False
