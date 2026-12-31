def transcribe(self, pcm16: bytes, model: VoiceModel) -> str:
    recognizer = self._get_recognizer(model)
    usable = len(pcm16) - (len(pcm16) % SAMPLE_WIDTH_BYTES)
    if usable == 0:
        return ""
    samples = [s / 32768.0 for (s,) in struct.iter_unpack("<h", pcm16[:usable])]
    with self._lock:
        hotwords = self._hotwords
        upper_vocab = self._upper_vocab
        valid_chars = self._valid_chars
    hw_str = _format_sherpa_hotwords(hotwords, upper_vocab=upper_vocab, valid_chars=valid_chars)
    stream = (
        recognizer.create_stream(hotwords=hw_str)
        if hw_str
        else recognizer.create_stream()
    )
    stream.accept_waveform(SAMPLE_RATE_HZ, samples)
    recognizer.decode_stream(stream)
    result = getattr(stream, "result", None)
    return str(getattr(result, "text", "")).strip()
