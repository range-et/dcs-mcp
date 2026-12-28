def speak(self, text: str) -> None:
    if not text.strip():
        return
    (self._cancel_armed if self._cancel_armed.is_set() else self._cancel).clear()
    if self._cancel.is_set():
        return
    assets = self._resolve_assets()
    played = False
    if assets is not None:
        key = (text, self.voice, self.speed, self.radio_effect, self.profile, self.gain)
        try:
            with self._lock:
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
            if cached is not None:
                pcm, sr = cached
            else:
                kokoro_mod = importlib.import_module('kokoro_onnx')
                np = importlib.import_module('numpy')
                with self._lock:
                    if self._engine is None:
                        self._engine = kokoro_mod.Kokoro(str(assets[0]), str(assets[1]))
                samples, sr_raw = self._engine.create(text, voice=self.voice, speed=self.speed, lang='en-us')
                sr = int(sr_raw)
                raw_pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype('<i2').tobytes()
                pcm = apply_radio_filter_pcm(raw_pcm, sample_rate=sr, profile=self.profile, gain=self.gain) if self.radio_effect else raw_pcm
                if len(text) <= KOKORO_CACHE_MAX_CHARS:
                    with self._lock:
                        if len(self._cache) >= KOKORO_CACHE_MAX:
                            self._cache.popitem(last=False)
                        self._cache[key] = (pcm, sr)
            if not self._cancel.is_set():
                played = play_pcm16_interruptible(pcm, sr, self._cancel, device=resolve_output_device(self.device_name))
        except Exception:
            played = False
    if not played and not self._cancel.is_set():
        self._fallback.speak(text)
