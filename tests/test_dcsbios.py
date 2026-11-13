# SPDX-License-Identifier: GPL-3.0-or-later
"""DCS-BIOS export stream decoding."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl.core.dcsbios import (
    ACFT_NAME,
    ALT_MSL_FT,
    FRAME_SYNC,
    HDG_DEG,
    MEMORY_SIZE,
    ExportMemory,
    decode_writes,
)
from dcsctl.core.errors import InvalidInputError


def encode(writes: list[tuple[int, bytes]], sync: bool = True) -> bytes:
    body = b"".join(a.to_bytes(2, "little") + len(d).to_bytes(2, "little") + d for a, d in writes)
    return (FRAME_SYNC if sync else b"") + body


writes_strategy = st.lists(
    st.integers(0, MEMORY_SIZE - 64).flatmap(
        lambda a: st.tuples(st.just(a), st.binary(min_size=0, max_size=64))
    ),
    max_size=20,
)


@given(writes_strategy, st.booleans())
def test_decode_round_trips_encoded_writes(writes: list[tuple[int, bytes]], sync: bool) -> None:
    assert decode_writes(encode(writes, sync)) == writes


def test_memory_reads_the_fields_seen_live() -> None:
    memory = ExportMemory()
    # Little-endian: 5233 ft = 0x1471; heading word carries fraction bits above bit 9.
    memory.apply(encode([(ACFT_NAME[0], b"F-15C\0garbage"), (ALT_MSL_FT, b"\x71\x14\x40\x86")]))
    assert memory.string(ACFT_NAME) == "F-15C"
    assert memory.u16(ALT_MSL_FT) == 5233
    assert memory.u16(HDG_DEG, 0x01FF) == 0x8640 & 0x01FF


def test_later_packets_overwrite_earlier_values() -> None:
    memory = ExportMemory()
    memory.apply(encode([(ALT_MSL_FT, (5233).to_bytes(2, "little"))]))
    memory.apply(encode([(ALT_MSL_FT, (5132).to_bytes(2, "little"))]))
    assert memory.u16(ALT_MSL_FT) == 5132


@pytest.mark.parametrize(
    "packet",
    [
        FRAME_SYNC + b"\x00\x00\x02",  # header cut short
        FRAME_SYNC + b"\x00\x00\x04\x00ab",  # data shorter than its length
        (MEMORY_SIZE - 1).to_bytes(2, "little") + b"\x02\x00ab",  # past the end of memory
    ],
)
def test_malformed_packets_are_rejected(packet: bytes) -> None:
    with pytest.raises(InvalidInputError):
        decode_writes(packet)
