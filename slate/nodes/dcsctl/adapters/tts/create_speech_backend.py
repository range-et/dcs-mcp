def create_speech_backend(
    voice: str = "af_heart",
    *,
    radio_effect: bool = True,
    model_dir: Path | None = None,
    speed: float = 1.0,
    profile: str = "intercom",
    gain: float = 1.2,
    device_name: str = "",
) -> SpeechBackend:
    key = voice.strip().lower()
    platform: str = sys.platform
    if key in ("sapi_female", "zira"):
        if platform == "win32":
            return WindowsSapiBackend(
                radio_effect=radio_effect,
                female=True,
                speed=speed,
                profile=profile,
                gain=gain,
                device_name=device_name,
            )
        return KokoroBackend(
            voice="af_heart",
            radio_effect=radio_effect,
            model_dir=model_dir,
            speed=speed,
            profile=profile,
            gain=gain,
            device_name=device_name,
        )
    if key == "sapi":
        return WindowsSapiBackend(
            radio_effect=radio_effect,
            female=False,
            speed=speed,
            profile=profile,
            gain=gain,
            device_name=device_name,
        )
    return KokoroBackend(
        voice=voice.strip() or "af_heart",
        radio_effect=radio_effect,
        model_dir=model_dir,
        speed=speed,
        profile=profile,
        gain=gain,
        device_name=device_name,
    )
