def transcribe(self, pcm16: bytes, model: VoiceModel) -> str:
    eff_model: VoiceModel = "base.en" if model.startswith("sherpa-") else model
    whisper = self._get_model(eff_model)
    np = importlib.import_module("numpy")
    usable = len(pcm16) - (len(pcm16) % SAMPLE_WIDTH_BYTES)
    if usable == 0:
        return ""
    raw = pcm16[:usable]
    if 0 < usable < SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES * 2:
        raw = raw + (b"\x00" * (SAMPLE_RATE_HZ * SAMPLE_WIDTH_BYTES))
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    with self._lock:
        hw = ", ".join(self._hotwords)
    kw: dict[str, Any] = {
        "beam_size": 2,
        "temperature": 0.0,
        "language": "en",
        "without_timestamps": True,
        "vad_filter": True,
        "vad_parameters": WHISPER_VAD_PARAMETERS,
        "condition_on_previous_text": False,
        "initial_prompt": AVIATION_INITIAL_PROMPT,
    }
    if hw:
        kw["hotwords"] = hw
    segments, _info = whisper.transcribe(audio, **kw)
    return " ".join(str(seg.text).strip() for seg in segments if str(seg.text).strip())
