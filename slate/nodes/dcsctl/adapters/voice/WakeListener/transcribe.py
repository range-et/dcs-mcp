def transcribe(self, pcm16: bytes, model: VoiceModel, follow_up: bool) -> tuple[str, str | None]:
    heard = clean_transcript(self.transcriber.transcribe(pcm16, model))
    command = match_wake_word(heard)
    if command is not None:
        return heard, command
    if follow_up and heard:
        return heard, heard
    return heard, None
