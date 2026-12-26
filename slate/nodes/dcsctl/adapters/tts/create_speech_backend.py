def create_speech_backend(
    voice: str = "af_heart",
    *,
    radio_effect: bool = True,
    model_dir: Path | None = None,
) -> SpeechBackend:
    if voice.strip().lower() == 'sapi':
        return WindowsSapiBackend(radio_effect=radio_effect)
    return KokoroBackend(
        voice=voice.strip() or 'af_heart',
        radio_effect=radio_effect,
        model_dir=model_dir
    )
