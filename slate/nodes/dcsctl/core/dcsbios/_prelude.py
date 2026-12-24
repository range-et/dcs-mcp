# SPDX-License-Identifier: GPL-3.0-or-later
"""Decode the DCS-BIOS export stream (DCS-Skunkworks fork) into a 64 KiB memory image.

Wire format, as written by the fork's ``BIOSStateMachine.lua`` and ``MemoryMap.lua``:
an optional frame sync ``55 55 55 55`` followed by write records
``address:u16le length:u16le data[length]``. Addresses below are from the fork's
``doc/json/MetadataStart.json`` and ``CommonData.json`` and may move between releases.
"""

FRAME_SYNC = b"\x55\x55\x55\x55"
MEMORY_SIZE = 0x10000
MAX_CHUNK_BYTES = 65535
MAX_FRAME_BYTES = 4 * MEMORY_SIZE

ACFT_NAME = (0x0000, 24)
# MetadataStart _ACFT_NAME, null-terminated string
DCS_BIOS_VERSION = (0x0400, 6)
# CommonData DCS_BIOS string
ALT_MSL_FT = 0x0434
# CommonData ALT_MSL_FT, u16
HDG_DEG = 0x0436
