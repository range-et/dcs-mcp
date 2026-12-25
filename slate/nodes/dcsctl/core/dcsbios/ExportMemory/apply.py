def apply(self, packet: bytes, received_at: float | None = None) -> None:
    if received_at is not None and (not math.isfinite(received_at) or received_at < 0):
        raise InvalidInputError("Invalid receive timestamp.")
    for address, data in decode_writes(packet):
        self._data[address : address + len(data)] = data
        self._seen[address : address + len(data)] = b"\x01" * len(data)
        self._updated[address : address + len(data)] = [received_at] * len(data)
    self.last_frame_at = received_at
