def _on_audio(self, indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
    raw = bytes(indata)
    with self._lock:
        self._frames.append(raw)
        self._recent.append(raw)
    cb = getattr(self, '_on_rms', None)
    if cb is not None and raw:
        with contextlib.suppress(Exception):
            cb(min(1.0, compute_rms_pcm16(raw) / 32768.0))
