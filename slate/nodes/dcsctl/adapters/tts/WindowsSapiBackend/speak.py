def speak(self, text: str) -> None:
    platform = sys.platform
    if platform != 'win32' or not text.strip():
        return
    if not self.radio_effect:
        env = {**os.environ, 'DCSCTL_TTS_TEXT': text}
        subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', _SAPI_SCRIPT],
            env=env, check=False, timeout=15,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        return
    with tempfile.TemporaryDirectory() as td:
        wav_path = str(Path(td) / 'radio.wav')
        env = {**os.environ, 'DCSCTL_TTS_TEXT': text, 'DCSCTL_TTS_WAV': wav_path}
        subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', _SAPI_WAV_SCRIPT],
            env=env, check=False, timeout=15,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        if Path(wav_path).exists():
            with wave.open(wav_path, 'rb') as wf:
                params = wf.getparams()
                raw = wf.readframes(wf.getnframes())
                filtered = (
                    apply_radio_filter_pcm(raw, params.framerate)
                    if params.sampwidth == 2 and params.nchannels == 1 else raw
                )
            with wave.open(wav_path, 'wb') as out_wf:
                out_wf.setparams(params)
                out_wf.writeframes(filtered)
            subprocess.run(
                ['powershell', '-NoProfile', '-NonInteractive', '-Command', _PLAY_WAV_SCRIPT],
                env=env, check=False, timeout=15,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
