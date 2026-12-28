def __init__(
    self,
    voice: str = "af_heart",
    *,
    radio_effect: bool = True,
    model_dir: Path | None = None,
    speed: float = 1.05,
    profile: str = "intercom",
    gain: float = 1.2,
    device_name: str = "",
    fallback: SpeechBackend | None = None,
) -> None:
    self.voice = voice or "af_heart"
    self.radio_effect = radio_effect
    self.model_dir = model_dir if model_dir is not None else default_kokoro_dir()
    self.speed = speed
    self.profile = profile
    self.gain = gain
    self.device_name = device_name
    self._fallback: SpeechBackend = fallback if fallback is not None else WindowsSapiBackend(radio_effect=radio_effect, female=True, speed=speed, profile=profile, gain=gain, device_name=device_name)
    self._lock = threading.Lock()
    self._cancel = threading.Event()
    self._cancel_armed = threading.Event()
    self._engine: Any = None
    self._cache: OrderedDict[tuple[str, str, float, bool, str, float], tuple[bytes, int]] = OrderedDict()
