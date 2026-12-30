def open(self) -> None:
    if self._stream is not None:
        return
    try:
        sounddevice = importlib.import_module('sounddevice')
    except ImportError as exc:
        raise DcsctlError(VOICE_INSTALL_HINT) from exc
    stream = sounddevice.InputStream(
        samplerate=SAMPLE_RATE_HZ,
        channels=CHANNELS,
        dtype='float32',
        blocksize=FRAME_SAMPLES,
        callback=self._on_audio
    )
    stream.start()
    self._stream = stream
