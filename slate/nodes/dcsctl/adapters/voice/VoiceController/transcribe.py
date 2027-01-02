def transcribe(self, pcm16: bytes, model: VoiceModel) -> str:
    try:
        raw = self.transcriber.transcribe(pcm16, model)
        cleaned = clean_transcript(raw)
        slices = getattr(self.capture, 'last_rms_slices', ())
        if not slices and len(pcm16) >= SAMPLE_WIDTH_BYTES:
            usable = len(pcm16) - (len(pcm16) % SAMPLE_WIDTH_BYTES)
            samples = [s / 32768.0 for (s,) in struct.iter_unpack('<h', pcm16[:usable])]
            slices = compute_rms_profile(samples)
        if cleaned and slices and max(slices) < 0.025 and is_steady_noise_filler(cleaned, slices):
            return ''
        return cleaned
    finally:
        self.state = 'idle'
