def stop(self) -> bytes:
    if self._stream is not None and self._capturing and PTT_POST_RELEASE_TAIL_S > 0:
        time.sleep(PTT_POST_RELEASE_TAIL_S)
    with self._lock:
        self._capturing = False
        chunks = self._recording
        self._recording = []
        self._recorded_samples = 0
        self._preroll.clear()
    samples = [v for chunk in chunks for v in chunk]
    self.last_rms_slices = compute_rms_profile(samples, RMS_PROFILE_SLICES)
    return normalize_float32_to_pcm16(samples)
