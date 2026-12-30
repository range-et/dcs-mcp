def recent_pcm(self) -> bytes:
    with self._lock:
        return b''.join(self._recent)
