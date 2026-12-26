def speak(self, text: str) -> None:
    platform = sys.platform
    if platform != 'win32' or not text.strip():
        return
    if not self.radio_effect:
        _run_powershell(_SAPI_SCRIPT, {**os.environ, 'DCSCTL_TTS_TEXT': text})
        return
    with tempfile.TemporaryDirectory() as td:
        wav_path = str(Path(td) / 'radio.wav')
        env = {**os.environ, 'DCSCTL_TTS_TEXT': text, 'DCSCTL_TTS_WAV': wav_path}
        _run_powershell(_SAPI_WAV_SCRIPT, env)
        if Path(wav_path).exists():
            with wave.open(wav_path, 'rb') as wf:
                params = wf.getparams()
                raw = wf.readframes(wf.getnframes())
                filtered = apply_radio_filter_pcm(raw, params.framerate) if params.sampwidth == 2 and params.nchannels == 1 else raw
            with wave.open(wav_path, 'wb') as out_wf:
                out_wf.setparams(params)
                out_wf.writeframes(filtered)
            _run_powershell(_PLAY_WAV_SCRIPT, env)
