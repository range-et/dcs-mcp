def read(self, memory: ExportMemory) -> str | int | None:
    if self.type == "string":
        return memory.string((self.address, self.max_length))
    value = memory.u16(self.address, self.mask)
    return None if value is None else value >> self.shift_by
