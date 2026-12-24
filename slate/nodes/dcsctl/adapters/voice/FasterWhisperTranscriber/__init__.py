def __init__(self) -> None:
    self._lock = threading.Lock()
    self._loaded_name: VoiceModel | None = None
    self._model: Any = None
