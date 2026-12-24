def observed(self, address: int, length: int) -> bool:
    if address < 0 or length < 1 or address + length > MEMORY_SIZE:
        raise InvalidInputError("Field is outside the DCS-BIOS address space.")
    return all(self._seen[address : address + length])
