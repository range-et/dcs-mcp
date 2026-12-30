def __init__(self, pre_roll_ms: int = 300, on_rms: Callable[[float], None] | None = None) -> None:
    frame_ms = (FRAME_SAMPLES * 1000.0) / SAMPLE_RATE_HZ
    preroll_frames = max(1, round(max(0, pre_roll_ms) / frame_ms))
    self._lock = threading.Lock()
    self._preroll: deque[tuple[float, ...]] = deque(maxlen=preroll_frames)
    self._recording: list[tuple[float, ...]] = []
    self._recorded_samples = 0
    self._capturing = False
    self._stream: Any = None
    self._on_rms = on_rms
    self.last_rms_slices: tuple[float, ...] = ()
