def stop(self) -> bytes:
    stream = self._stream
    self._stream = None
    if stream is not None:
        try:
            stream.stop()
        finally:
            stream.close()
    with self._lock:
        data = bytes(self._buffer)
        self._buffer.clear()
    return data
