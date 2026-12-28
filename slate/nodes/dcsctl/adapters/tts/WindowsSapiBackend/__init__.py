def __init__(
    self,
    *,
    radio_effect: bool = False,
    female: bool = False,
    speed: float = 1.0,
    profile: str = "intercom",
    gain: float = 1.2,
    device_name: str = "",
) -> None:
    self.radio_effect = radio_effect
    self.female = female
    self.speed = speed
    self.profile = profile
    self.gain = gain
    self.device_name = device_name
    self._cancel = threading.Event()
    self._cancel_armed = threading.Event()
    self._worker: PersistentSapiWorker | None = None
    self._ps_procs: list[Any] = []
