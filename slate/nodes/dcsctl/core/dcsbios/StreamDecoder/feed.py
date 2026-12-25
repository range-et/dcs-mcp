def feed(self, chunk: bytes) -> list[bytes]:
    """Return validated, complete frame bodies; preserve split sync/header/data."""
    if len(chunk) > MAX_CHUNK_BYTES:
        raise InvalidInputError("DCS-BIOS receive chunk exceeds the size limit.")
    self._buffer.extend(chunk)
    frames: list[bytes] = []
    while self._advance(frames):
        pass
    return frames
