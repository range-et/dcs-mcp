# SPDX-License-Identifier: GPL-3.0-or-later
"""Decode the DCS-BIOS export stream (DCS-Skunkworks fork) into a 64 KiB memory image.

Wire format, as written by the fork's ``BIOSStateMachine.lua`` and ``MemoryMap.lua``:
an optional frame sync ``55 55 55 55`` followed by write records
``address:u16le length:u16le data[length]``. Addresses below are from the fork's
``doc/json/MetadataStart.json`` and ``CommonData.json`` and may move between releases.
"""

import math

from dcsctl.core.errors import InvalidInputError

FRAME_SYNC = b"\x55\x55\x55\x55"
MEMORY_SIZE = 0x10000
MAX_CHUNK_BYTES = 65535
MAX_FRAME_BYTES = 4 * MEMORY_SIZE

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
        self._seen = bytearray(MEMORY_SIZE)
        self._updated: list[float | None] = [None] * MEMORY_SIZE
        self.last_frame_at: float | None = None

    def apply(self, packet: bytes, received_at: float | None = None) -> None:
        if received_at is not None and (not math.isfinite(received_at) or received_at < 0):
            raise InvalidInputError("Invalid receive timestamp.")
        for address, data in decode_writes(packet):
            self._data[address : address + len(data)] = data
            self._seen[address : address + len(data)] = b"\x01" * len(data)
            self._updated[address : address + len(data)] = [received_at] * len(data)
        self.last_frame_at = received_at

    def oldest_update(self, address: int, length: int) -> float | None:
        if not self.observed(address, length):
            return None
        times = self._updated[address : address + length]
        return None if any(t is None for t in times) else min(t for t in times if t is not None)

    def observed(self, address: int, length: int) -> bool:
        if address < 0 or length < 1 or address + length > MEMORY_SIZE:
            raise InvalidInputError("Field is outside the DCS-BIOS address space.")
        return all(self._seen[address : address + length])

    def string(self, field: tuple[int, int]) -> str | None:
        address, length = field
        self.observed(address, length)  # validate the complete field range
        raw = bytes(self._data[address : address + length]).split(b"\0", 1)[0]
        # A received terminator is enough; the unused tail need not have arrived.
        required = min(len(raw) + 1, length)
        if not self.observed(address, required):
            return None
        return raw.decode("ascii", errors="replace")

    def u16(self, address: int, mask: int = 0xFFFF) -> int | None:
        if not 0 <= mask <= 0xFFFF:
            raise InvalidInputError("Integer mask must fit a 16-bit word.")
        if not self.observed(address, 2):
            return None
        return int.from_bytes(self._data[address : address + 2], "little") & mask


class StreamDecoder:
    """Bounded incremental framing for the DCS-BIOS export protocol.

    Upstream reserves four 0x55 bytes for synchronization, including inside payloads.
    Ignore pre-sync bytes; commit a whole update only at the following sync so partial
    strings cannot escape. An unfinished final frame is deliberately not published.
    UDP loss/reordering that still forms valid records is not detectable by this wire
    protocol. Framing is not proof of a complete or fresh aircraft snapshot.
    """

    def __init__(self, max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        if not 4 <= max_frame_bytes <= MAX_FRAME_BYTES:
            raise InvalidInputError("Invalid DCS-BIOS frame size limit.")
        self._limit = max_frame_bytes
        self._buffer = bytearray()
        self._frame = bytearray()
        self._synced = False
        self.rejected_frames = 0

    @property
    def buffered_bytes(self) -> int:
        return len(self._buffer) + len(self._frame)

    def feed(self, chunk: bytes) -> list[bytes]:
        """Return validated, complete frame bodies; preserve split sync/header/data."""
        if len(chunk) > MAX_CHUNK_BYTES:
            raise InvalidInputError("DCS-BIOS receive chunk exceeds the size limit.")
        self._buffer.extend(chunk)
        frames: list[bytes] = []
        while self._advance(frames):
            pass
        return frames

    def _advance(self, frames: list[bytes]) -> bool:
        if not self._synced:
            marker = self._buffer.find(FRAME_SYNC)
            if marker < 0:
                self._buffer = self._buffer[-3:]
                return False
            del self._buffer[: marker + 4]
            self._synced = True
        if self._buffer.startswith(FRAME_SYNC):
            if self._frame:
                frames.append(bytes(self._frame))
            self._frame.clear()
            del self._buffer[:4]
            return True
        if len(self._buffer) < 4:
            return False
        return self._record()

    def _record(self) -> bool:
        address = int.from_bytes(self._buffer[:2], "little")
        length = int.from_bytes(self._buffer[2:4], "little")
        end = 4 + length
        if (
            address % 2
            or not length
            or length % 2
            or address + length > MEMORY_SIZE
            or len(self._frame) + end > self._limit
        ):
            return self._reject()
        if len(self._buffer) < end:
            if FRAME_SYNC in self._buffer:
                return self._reject()
            return False
        # Look ahead when data ends in 0x55: a sync may overlap the claimed record
        # after loss/truncation, or legitimately follow data ending in up to three U's.
        # Wait for the full lookahead, making the choice independent of recv chunks.
        if self._buffer[end - 1] == 0x55 and len(self._buffer) < end + 4:
            return False
        marker = self._buffer.find(FRAME_SYNC)
        if 0 <= marker < end and not (
            marker >= end - 3 and self._buffer[end : end + 4] == FRAME_SYNC
        ):
            return self._reject()
        self._frame.extend(self._buffer[:end])
        del self._buffer[:end]
        return True

    def _reject(self) -> bool:
        self.rejected_frames += 1
        self._frame.clear()
        self._synced = False
        return True
