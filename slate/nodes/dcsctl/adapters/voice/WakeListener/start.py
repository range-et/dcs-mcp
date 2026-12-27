def start(self) -> None:
    if self.running:
        return
    self.segmenter = UtteranceSegmenter()
    self.capture.start()
    self.running = True
