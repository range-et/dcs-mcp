def transcribe(self, pcm16: bytes, model: VoiceModel, follow_up: bool) -> tuple[str, str | None]:
    heard = clean_transcript(self.transcriber.transcribe(pcm16, model))
    if follow_up and heard:
        return heard, heard
    return heard, match_wake_word(heard)
