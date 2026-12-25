def __init__(self, max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
    if not 4 <= max_frame_bytes <= MAX_FRAME_BYTES:
        raise InvalidInputError("Invalid DCS-BIOS frame size limit.")
    self._limit = max_frame_bytes
    self._buffer = bytearray()
    self._frame = bytearray()
    self._synced = False
    self.rejected_frames = 0
