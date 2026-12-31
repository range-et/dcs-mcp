def open(self) -> None:
    if self._stream is not None:
        return
    try:
        sounddevice = importlib.import_module("sounddevice")
    except ImportError as exc:
        raise DcsctlError(VOICE_INSTALL_HINT) from exc
    device: int | None = None
    query_apis = getattr(sounddevice, "query_hostapis", None)
    if callable(query_apis):
        try:
            for api in query_apis():
                if "wasapi" in str(api.get("name", "")).lower():
                    idx = api.get("default_input_device", -1)
                    if isinstance(idx, int) and idx >= 0:
                        device = idx
                        break
        except Exception:
            device = None
    kw: dict[str, Any] = {
        "samplerate": SAMPLE_RATE_HZ,
        "channels": CHANNELS,
        "dtype": "float32",
        "blocksize": FRAME_SAMPLES,
        "callback": self._on_audio,
    }
    if device is not None:
        kw["device"] = device
    stream = None
    try:
        stream = sounddevice.InputStream(**kw)
        stream.start()
    except Exception:
        if stream is not None:
            with contextlib.suppress(Exception):
                stream.close()
        if "device" not in kw:
            raise
        kw.pop("device", None)
        stream = sounddevice.InputStream(**kw)
        try:
            stream.start()
        except Exception:
            with contextlib.suppress(Exception):
                stream.close()
            raise
    self._stream = stream
