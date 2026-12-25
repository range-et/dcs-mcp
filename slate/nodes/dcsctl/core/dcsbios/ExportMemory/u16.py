def u16(self, address: int, mask: int = 0xFFFF) -> int | None:
    if not 0 <= mask <= 0xFFFF:
        raise InvalidInputError("Integer mask must fit a 16-bit word.")
    if not self.observed(address, 2):
        return None
    return int.from_bytes(self._data[address : address + 2], "little") & mask
