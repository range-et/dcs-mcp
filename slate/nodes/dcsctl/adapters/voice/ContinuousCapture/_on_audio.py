def _on_audio(self, indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
    with self._lock:
        self._frames.append(bytes(indata))
