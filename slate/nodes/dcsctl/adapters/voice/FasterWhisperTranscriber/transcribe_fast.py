def transcribe_fast(self, pcm16: bytes, model: VoiceModel) -> str:
    eff_model: VoiceModel = 'base.en' if model.startswith('sherpa-') else model
    whisper = self._get_model(eff_model)
    np = importlib.import_module('numpy')
    usable = len(pcm16) - (len(pcm16) % SAMPLE_WIDTH_BYTES)
    audio = np.frombuffer(pcm16[:usable], dtype=np.int16).astype(np.float32) / 32768.0
    segments, _info = whisper.transcribe(audio, beam_size=1, vad_filter=True, condition_on_previous_text=False, initial_prompt='Joker. Hey Joker. Stop. Shut up. Quiet. Cancel.')
    return ' '.join(str(seg.text).strip() for seg in segments if str(seg.text).strip())
