def pcm16_to_wav_bytes(pcm16: bytes) -> bytes:
    """Wrap raw 16 kHz mono int16 PCM bytes in a standard RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(CHANNELS)
        wav.setsampwidth(SAMPLE_WIDTH_BYTES)
        wav.setframerate(SAMPLE_RATE_HZ)
        wav.writeframes(pcm16)
    return buf.getvalue()
