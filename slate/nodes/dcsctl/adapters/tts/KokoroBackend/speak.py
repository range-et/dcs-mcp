def speak(self, text: str) -> None:
    if not text.strip():
        return
    assets = self._resolve_assets()
    if assets is None:
        self._fallback.speak(text)
        return
    try:
        kokoro_mod = importlib.import_module('kokoro_onnx')
        np = importlib.import_module('numpy')
        sd = importlib.import_module('sounddevice')
        with self._lock:
            if self._engine is None:
                self._engine = kokoro_mod.Kokoro(str(assets[0]), str(assets[1]))
            samples, sr = self._engine.create(text, voice=self.voice, speed=self.speed, lang='en-us')
            if self.radio_effect:
                pcm16 = (np.clip(samples, -1.0, 1.0) * 32767.0).astype('<i2').tobytes()
                filtered = apply_radio_filter_pcm(pcm16, sample_rate=int(sr))
                sd.play(np.frombuffer(filtered, dtype='<i2'), samplerate=int(sr), blocking=True)
            else:
                sd.play(samples, samplerate=int(sr), blocking=True)
    except Exception:
        self._fallback.speak(text)
