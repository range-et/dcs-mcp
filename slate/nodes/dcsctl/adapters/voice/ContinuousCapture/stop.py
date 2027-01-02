def stop(self) -> None:
    stream = self._stream
    self._stream = None
    if stream is not None:
        try:
            stream.stop()
        finally:
            stream.close()
    with self._lock:
        self._frames.clear()
        self._recent.clear()
