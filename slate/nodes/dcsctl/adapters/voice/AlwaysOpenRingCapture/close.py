def close(self) -> None:
    stream = self._stream
    self._stream = None
    if stream is not None:
        try:
            stream.stop()
        finally:
            stream.close()
    with self._lock:
        self._capturing = False
        self._preroll.clear()
        self._recording.clear()
        self._recorded_samples = 0
