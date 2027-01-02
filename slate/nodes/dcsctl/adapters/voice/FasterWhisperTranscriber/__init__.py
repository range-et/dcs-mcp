def __init__(self, cpu_threads: int = 0) -> None:
    self._lock = threading.Lock()
    self._loaded_name: VoiceModel | None = None
    self._model: Any = None
    self._hotwords: tuple[str, ...] = ()
    self._cpu_threads = (
        max(1, int(cpu_threads))
        if cpu_threads > 0
        else max(2, min(4, (os.cpu_count() or 4) // 2))
    )
