def poll(self) -> list[bytes]:
    if not self.running:
        return []
    utterances: list[bytes] = []
    for frame in self.capture.drain():
        utterance = self.segmenter.feed(frame)
        if utterance is not None:
            utterances.append(utterance)
    return utterances
