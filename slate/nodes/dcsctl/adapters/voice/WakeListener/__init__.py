def __init__(self, capture: ContinuousCapture | None = None, transcriber: SpeechTranscriber | None = None) -> None:
    self.capture = capture if capture is not None else ContinuousCapture()
    self.transcriber = transcriber if transcriber is not None else FasterWhisperTranscriber()
    self.segmenter = UtteranceSegmenter()
    self.running = False
