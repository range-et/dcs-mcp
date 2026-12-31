def warm(self, model: VoiceModel = "sherpa-parakeet") -> None:
    self._get_recognizer(model)
