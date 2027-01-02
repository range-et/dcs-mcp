def start(self) -> None:
    self.open()
    with self._lock:
        self._recording = list(self._preroll)
        self._recorded_samples = sum(len(chunk) for chunk in self._recording)
        self._capturing = True
