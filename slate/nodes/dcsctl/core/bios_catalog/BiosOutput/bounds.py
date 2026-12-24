@model_validator(mode="after")
def bounds(self) -> Self:
    size = self.max_length if self.type == "string" else 2
    if self.address % 2 or self.address + size > 65536:
        raise ValueError("unaligned or out-of-range output")
    if self.type == "integer" and (not self.mask or not self.mask >> self.shift_by):
        raise ValueError("empty integer mask after shift")
    return self
