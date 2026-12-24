def string(self, field: tuple[int, int]) -> str | None:
    address, length = field
    self.observed(address, length)  # validate the complete field range
    raw = bytes(self._data[address : address + length]).split(b"\0", 1)[0]
    # A received terminator is enough; the unused tail need not have arrived.
    required = min(len(raw) + 1, length)
    if not self.observed(address, required):
        return None
    return raw.decode("ascii", errors="replace")
