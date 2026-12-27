def __init__(
    self,
    voice: str = "af_heart",
    *,
    radio_effect: bool = True,
    model_dir: Path | None = None,
    speed: float = 1.05,
    fallback: SpeechBackend | None = None,
) -> None:
    self.voice = voice or 'af_heart'
    self.radio_effect = radio_effect
    self.model_dir = model_dir if model_dir is not None else default_kokoro_dir()
    self.speed = speed
    self._fallback: SpeechBackend = fallback if fallback is not None else WindowsSapiBackend(radio_effect=radio_effect)
    self._lock = threading.Lock()
    self._engine: Any = None
