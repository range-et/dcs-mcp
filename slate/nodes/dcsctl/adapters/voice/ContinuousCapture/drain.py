def drain(self) -> list[bytes]:
    with self._lock:
        frames = list(self._frames)
        self._frames.clear()
        return frames
