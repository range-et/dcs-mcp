def _record(self) -> bool:
    address = int.from_bytes(self._buffer[:2], "little")
    length = int.from_bytes(self._buffer[2:4], "little")
    end = 4 + length
    if (
        address % 2
        or not length
        or length % 2
        or address + length > MEMORY_SIZE
        or len(self._frame) + end > self._limit
    ):
        return self._reject()
    if len(self._buffer) < end:
        if FRAME_SYNC in self._buffer:
            return self._reject()
        return False
    # Look ahead when data ends in 0x55: a sync may overlap the claimed record
    # after loss/truncation, or legitimately follow data ending in up to three U's.
    # Wait for the full lookahead, making the choice independent of recv chunks.
    if self._buffer[end - 1] == 0x55 and len(self._buffer) < end + 4:
        return False
    marker = self._buffer.find(FRAME_SYNC)
    if 0 <= marker < end and not (
        marker >= end - 3 and self._buffer[end : end + 4] == FRAME_SYNC
    ):
        return self._reject()
    self._frame.extend(self._buffer[:end])
    del self._buffer[:end]
    return True
