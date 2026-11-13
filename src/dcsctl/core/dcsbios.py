# SPDX-License-Identifier: GPL-3.0-or-later
"""Decode the DCS-BIOS export stream (DCS-Skunkworks fork) into a 64 KiB memory image.

Wire format, as written by the fork's ``BIOSStateMachine.lua`` and ``MemoryMap.lua``:
an optional frame sync ``55 55 55 55`` followed by write records
``address:u16le length:u16le data[length]``. Addresses below are from the fork's
``doc/json/MetadataStart.json`` and ``CommonData.json`` and may move between releases.
"""

from dcsctl.core.errors import InvalidInputError

FRAME_SYNC = b"\x55\x55\x55\x55"
MEMORY_SIZE = 0x10000

ACFT_NAME = (0x0000, 24)  # MetadataStart _ACFT_NAME, null-terminated string
DCS_BIOS_VERSION = (0x0400, 6)  # CommonData DCS_BIOS string
ALT_MSL_FT = 0x0434  # CommonData ALT_MSL_FT, u16
HDG_DEG = 0x0436  # CommonData HDG_DEG, u16 masked with 0x01FF


def decode_writes(packet: bytes) -> list[tuple[int, bytes]]:
    """The ``(address, data)`` writes in one export packet."""
    offset = 0
    writes: list[tuple[int, bytes]] = []
    while offset < len(packet):
        if packet.startswith(FRAME_SYNC, offset):
            offset += len(FRAME_SYNC)
            continue
        if offset + 4 > len(packet):
            raise InvalidInputError(f"Truncated write header at byte {offset}.")
        address = int.from_bytes(packet[offset : offset + 2], "little")
        length = int.from_bytes(packet[offset + 2 : offset + 4], "little")
        start, end = offset + 4, offset + 4 + length
        if end > len(packet) or address + length > MEMORY_SIZE:
            raise InvalidInputError(f"Write at {address:#06x} of {length} bytes overruns.")
        writes.append((address, packet[start:end]))
        offset = end
    return writes


class ExportMemory:
    """The receiver's copy of the exported memory, updated packet by packet."""

    def __init__(self) -> None:
        self._data = bytearray(MEMORY_SIZE)

    def apply(self, packet: bytes) -> None:
        for address, data in decode_writes(packet):
            self._data[address : address + len(data)] = data

    def string(self, field: tuple[int, int]) -> str:
        address, length = field
        raw = bytes(self._data[address : address + length]).split(b"\0", 1)[0]
        return raw.decode("ascii", errors="replace").strip()

    def u16(self, address: int, mask: int = 0xFFFF) -> int:
        return int.from_bytes(self._data[address : address + 2], "little") & mask
