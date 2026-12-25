def oldest_update(self, address: int, length: int) -> float | None:
    if not self.observed(address, length):
        return None
    times = self._updated[address : address + length]
    return None if any(t is None for t in times) else min(t for t in times if t is not None)
