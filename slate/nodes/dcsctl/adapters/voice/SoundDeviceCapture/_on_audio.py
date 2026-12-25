def _on_audio(self, indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
    chunk = bytes(indata)
    with self._lock:
        remaining = MAX_RECORD_BYTES - len(self._buffer)
        if remaining > 0:
            self._buffer.extend(chunk[:remaining])
