def _advance(self, frames: list[bytes]) -> bool:
    if not self._synced:
        marker = self._buffer.find(FRAME_SYNC)
        if marker < 0:
            self._buffer = self._buffer[-3:]
            return False
        del self._buffer[: marker + 4]
        self._synced = True
    if self._buffer.startswith(FRAME_SYNC):
        if self._frame:
            frames.append(bytes(self._frame))
        self._frame.clear()
        del self._buffer[:4]
        return True
    if len(self._buffer) < 4:
        return False
    return self._record()
