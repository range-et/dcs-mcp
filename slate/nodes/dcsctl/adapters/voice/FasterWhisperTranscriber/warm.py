def warm(self, model: VoiceModel = "base.en") -> None:
    eff_model: VoiceModel = "base.en" if model.startswith("sherpa-") else model
    self._get_model(eff_model)
