def _get_model(self, model_name: VoiceModel) -> Any:
    with self._lock:
        if self._model is not None and self._loaded_name == model_name:
            return self._model
        try:
            faster_whisper = importlib.import_module("faster_whisper")
        except ImportError as exc:
            raise DcsctlError(VOICE_INSTALL_HINT) from exc
        self._model = faster_whisper.WhisperModel(
            model_name, device="cpu", compute_type="int8", cpu_threads=self._cpu_threads
        )
        self._loaded_name = model_name
        return self._model
