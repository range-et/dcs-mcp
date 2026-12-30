def create_transcriber(backend: Literal["auto", "sherpa", "faster_whisper"] = "auto", model_dir: str | None = None) -> SpeechTranscriber:
    if backend == "faster_whisper":
        return FasterWhisperTranscriber()
    sherpa = SherpaOnnxTranscriber(model_dir=model_dir)
    if backend == "sherpa" or sherpa.is_available():
        return sherpa
    return FasterWhisperTranscriber()
