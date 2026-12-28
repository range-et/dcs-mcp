def speak(self, text: str) -> None:
    platform = sys.platform
    if platform != 'win32' or not text.strip():
        return
    if self._cancel_armed.is_set():
        self._cancel_armed.clear()
    else:
        self._cancel.clear()
    if self._cancel.is_set():
        return
    if self.female:
        if self._worker is None:
            self._worker = register_worker(PersistentSapiWorker(female=True, speed=self.speed))
        played = speak_with_persistent_sapi(self._worker, text, self._cancel, radio_effect=self.radio_effect, profile=self.profile, gain=self.gain, device_name=self.device_name)
        if played or self._cancel.is_set():
            return
    if not self.radio_effect:
        _run_powershell(_SAPI_SCRIPT, {**os.environ, 'DCSCTL_TTS_TEXT': text}, self._cancel, self._ps_procs)
        return
    with tempfile.TemporaryDirectory() as td:
        wav_path = str(Path(td) / 'radio.wav')
        env = {**os.environ, 'DCSCTL_TTS_TEXT': text, 'DCSCTL_TTS_WAV': wav_path}
        if _run_powershell(_SAPI_WAV_SCRIPT, env, self._cancel, self._ps_procs) and not self._cancel.is_set() and Path(wav_path).exists():
            with wave.open(wav_path, 'rb') as wf:
                params = wf.getparams()
                raw = wf.readframes(wf.getnframes())
                filtered = apply_radio_filter_pcm(raw, params.framerate, profile=self.profile, gain=self.gain) if params.sampwidth == 2 and params.nchannels == 1 else raw
            with wave.open(wav_path, 'wb') as out_wf:
                out_wf.setparams(params)
                out_wf.writeframes(filtered)
            if not self._cancel.is_set():
                _run_powershell(_PLAY_WAV_SCRIPT, env, self._cancel, self._ps_procs)
