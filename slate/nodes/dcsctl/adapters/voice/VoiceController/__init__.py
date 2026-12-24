def __init__(
    self,
    capture: AudioCapture | None = None,
    transcriber: SpeechTranscriber | None = None,
    poller: KeyPoller | None = None,
) -> None:
    self.capture: AudioCapture = capture or SoundDeviceCapture()
    self.transcriber: SpeechTranscriber = transcriber or FasterWhisperTranscriber()
    self.ptt = PttEdgeTracker(poller)
    self.poller: KeyPoller = self.ptt.poller
    self.state: VoiceState = "idle"
