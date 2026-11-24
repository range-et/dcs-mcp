# SPDX-License-Identifier: GPL-3.0-or-later
"""Validated DCS-BIOS output descriptions; no hard-coded aircraft addresses."""

from typing import Literal, Self

from pydantic import Field, model_validator

from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.models import StrictModel


class BiosOutput(StrictModel):
    type: Literal["integer", "string"]
    address: int = Field(ge=0, le=65535)
    mask: int = Field(default=65535, ge=0, le=65535)
    shift_by: int = Field(default=0, ge=0, le=15)
    max_length: int = Field(default=2, ge=1, le=4096)
    suffix: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=1000)
    max_value: int | None = Field(default=None, ge=0, le=65535)

    @model_validator(mode="after")
    def bounds(self) -> Self:
        size = self.max_length if self.type == "string" else 2
        if self.address % 2 or self.address + size > 65536:
            raise ValueError("unaligned or out-of-range output")
        if self.type == "integer" and (not self.mask or not self.mask >> self.shift_by):
            raise ValueError("empty integer mask after shift")
        return self

    def read(self, memory: ExportMemory) -> str | int | None:
        if self.type == "string":
            return memory.string((self.address, self.max_length))
        value = memory.u16(self.address, self.mask)
        return None if value is None else value >> self.shift_by


class BiosInput(StrictModel):
    interface: str = Field(max_length=100)
    max_value: int | None = Field(default=None, ge=0, le=65535)
    argument: str | None = Field(default=None, max_length=100)


class BiosControl(StrictModel):
    identifier: str = Field(pattern=r"^[A-Za-z0-9_]+$", max_length=200)
    module: str
    category: str
    description: str
    control_type: str = Field(default="", max_length=100)
    outputs: tuple[BiosOutput, ...]
    inputs: tuple[BiosInput, ...]


class BiosCatalog(StrictModel):
    aircraft: str
    modules: tuple[str, ...]
    controls: tuple[BiosControl, ...]
    definition_hashes: dict[str, str]

    def control(self, identifier: str) -> BiosControl | None:
        return next((c for c in self.controls if c.identifier == identifier), None)
