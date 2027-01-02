def transcribe(self, pcm16: bytes, model: VoiceModel, follow_up: bool) -> tuple[str, str | None]:
    heard = clean_transcript(self.transcriber.transcribe(pcm16, model))
    if heard and len(pcm16) >= SAMPLE_WIDTH_BYTES:
        usable = len(pcm16) - (len(pcm16) % SAMPLE_WIDTH_BYTES)
        samples = [s / 32768.0 for (s,) in struct.iter_unpack('<h', pcm16[:usable])]
        slices = compute_rms_profile(samples)
        if slices and max(slices) < 0.025 and is_steady_noise_filler(heard, slices):
            return '', None
    command = match_wake_word(heard)
    if command is not None:
        return heard, command
    if follow_up and heard:
        return heard, heard
    return heard, None
