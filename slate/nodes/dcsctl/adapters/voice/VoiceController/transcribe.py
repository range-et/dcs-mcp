def transcribe(self, pcm16: bytes, model: VoiceModel) -> str:
    try:
        raw = self.transcriber.transcribe(pcm16, model)
        return clean_transcript(raw)
    finally:
        self.state = "idle"
