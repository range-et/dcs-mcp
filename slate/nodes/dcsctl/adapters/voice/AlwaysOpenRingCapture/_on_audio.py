def _on_audio(self, indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
    raw = indata.reshape(-1).tolist() if hasattr(indata, "reshape") else list(indata)
    chunk = tuple(float(x[0]) if isinstance(x, list | tuple) else float(x) for x in raw)
    if not chunk:
        return
    rms = math.sqrt(sum(v * v for v in chunk) / len(chunk))
    max_samples = MAX_RECORD_BYTES // SAMPLE_WIDTH_BYTES
    with self._lock:
        self._preroll.append(chunk)
        if self._capturing:
            remaining = max_samples - self._recorded_samples
            if remaining > 0:
                piece = chunk[:remaining]
                self._recording.append(piece)
                self._recorded_samples += len(piece)
    if self._on_rms is not None:
        with contextlib.suppress(Exception):
            self._on_rms(rms)
