def start(self) -> None:
    try:
        sounddevice = importlib.import_module('sounddevice')
    except ImportError as exc:
        raise DcsctlError(VOICE_INSTALL_HINT) from exc
    with self._lock:
        self._frames.clear()
    self._stream = sounddevice.RawInputStream(
        samplerate=SAMPLE_RATE_HZ,
        channels=CHANNELS,
        dtype='int16',
        blocksize=FRAME_SAMPLES,
        callback=self._on_audio
    )
    self._stream.start()
