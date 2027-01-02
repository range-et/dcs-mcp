def __init__(
    self, model_dir: str | Path | None = None, num_threads: int = 2, hotwords_score: float = 1.5
) -> None:
    self._lock = threading.Lock()
    self._model_dir: Path | None = Path(model_dir) if model_dir is not None else None
    self._num_threads = (
        max(1, num_threads)
        if num_threads > 0
        else max(2, min(4, (os.cpu_count() or 4) // 2))
    )
    self._hotwords_score = float(hotwords_score)
    self._hotwords: tuple[str, ...] = ()
    self._upper_vocab: bool = False
    self._valid_chars: frozenset[str] | None = None
    self._loaded_name: str | None = None
    self._recognizer: Any = None
