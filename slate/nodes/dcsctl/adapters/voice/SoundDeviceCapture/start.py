def start(self) -> None:
    try:
        sounddevice = importlib.import_module("sounddevice")
    except ImportError as exc:
        raise DcsctlError(VOICE_INSTALL_HINT) from exc
    with self._lock:
        self._buffer.clear()
    stream = sounddevice.RawInputStream(
        samplerate=SAMPLE_RATE_HZ,
        channels=CHANNELS,
        dtype="int16",
        callback=self._on_audio,
    )
    stream.start()
    self._stream = stream
