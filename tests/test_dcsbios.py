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
    StreamDecoder,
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


def test_unobserved_is_not_zero_and_partial_strings_are_unavailable() -> None:
    memory = ExportMemory()
    assert memory.u16(0) is None
    assert memory.string((0, 6)) is None
    memory.apply(encode([(0, b"AB")]))
    assert memory.string((0, 6)) is None
    memory.apply(encode([(2, b"\0\0")]))
    assert memory.string((0, 6)) == "AB"
    assert memory.u16(2) == 0
    # A fully observed string does not require a terminator beyond its declared end.
    assert memory.string((0, 2)) == "AB"


def test_bad_packet_cannot_partially_change_memory() -> None:
    memory = ExportMemory()
    memory.apply(encode([(0, b"AB")]))
    with pytest.raises(InvalidInputError):
        memory.apply(encode([(0, b"CD")]) + b"\x00")
    assert memory.string((0, 2)) == "AB"
    assert memory.u16(2) is None


@pytest.mark.parametrize("field", [(-1, 1), (0, 0), (0, -1), (65535, 2)])
def test_field_bounds_are_validated(field: tuple[int, int]) -> None:
    with pytest.raises(InvalidInputError):
        ExportMemory().string(field)


@pytest.mark.parametrize("mask", [-1, 65536])
def test_integer_mask_bounds(mask: int) -> None:
    with pytest.raises(InvalidInputError):
        ExportMemory().u16(0, mask)


@given(st.lists(st.integers(1, 32), min_size=1, max_size=30))
def test_stream_is_independent_of_receive_chunk_boundaries(sizes: list[int]) -> None:
    frames = [encode([(0, b"F-15C\0")], False), encode([(0x400, b"\x55\x55\x00\x55")], False)]
    wire = b"ignored prefix" + FRAME_SYNC + FRAME_SYNC.join(frames) + FRAME_SYNC
    decoder = StreamDecoder()
    actual: list[bytes] = []
    offset = 0
    for size in sizes:
        actual.extend(decoder.feed(wire[offset : offset + size]))
        offset += size
    actual.extend(decoder.feed(wire[offset:]))
    assert actual == frames
    assert decoder.rejected_frames == 0


def test_stream_waits_for_sync_and_never_publishes_unfinished_frame() -> None:
    decoder = StreamDecoder()
    frame = encode([(0, b"AB")], False)
    assert decoder.feed(frame) == []  # connecting mid-stream is not a frame boundary
    assert decoder.feed(FRAME_SYNC + frame[:-1]) == []
    assert decoder.feed(frame[-1:]) == []
    assert decoder.feed(FRAME_SYNC) == [frame]
    assert decoder.feed(FRAME_SYNC) == []  # empty updates don't count as observations


@pytest.mark.parametrize("tail", [b"ABC\x55", b"AB\x55\x55", b"A\x55\x55\x55"])
def test_trailing_sync_bytes_survive_every_single_split(tail: bytes) -> None:
    frame = encode([(0, tail)], False)
    wire = FRAME_SYNC + frame + FRAME_SYNC
    for split in range(len(wire) + 1):
        decoder = StreamDecoder()
        assert decoder.feed(wire[:split]) + decoder.feed(wire[split:]) == [frame]


def test_frame_limit_counts_all_records_and_rejects_atomically() -> None:
    frame = encode([(0, b"AB"), (2, b"CD")], False)
    decoder = StreamDecoder(max_frame_bytes=len(frame))
    assert decoder.feed(FRAME_SYNC + frame + FRAME_SYNC) == [frame]
    decoder = StreamDecoder(max_frame_bytes=len(frame) - 1)
    assert decoder.feed(FRAME_SYNC + frame + FRAME_SYNC) == []
    assert decoder.rejected_frames == 1


@pytest.mark.parametrize(
    "bad",
    [
        b"\x00",
        b"\x00\x00\x04\x00AB",
        b"\xfe\xff\x04\x00ABCD",
        encode([(1, b"AB")], False),
        encode([(0, b"A")], False),
        encode([(0, b"")], False),
    ],
)
def test_stream_rejects_whole_bad_frame_then_recovers(bad: bytes) -> None:
    decoder = StreamDecoder()
    good = encode([(0, b"AB")], False)
    assert decoder.feed(FRAME_SYNC + bad + FRAME_SYNC + good + FRAME_SYNC) == [good]
    assert decoder.rejected_frames == 1


def test_buffer_is_bounded_and_can_resync_after_overflow() -> None:
    decoder = StreamDecoder(max_frame_bytes=8)
    assert decoder.feed(b"x" * 65535) == []
    assert decoder.buffered_bytes <= 3
    assert decoder.feed(FRAME_SYNC + b"x" * 100 + FRAME_SYNC[:2]) == []
    assert decoder.buffered_bytes <= 3
    good = encode([(0, b"AB")], False)
    assert decoder.feed(FRAME_SYNC[2:] + good + FRAME_SYNC) == [good]
    assert decoder.rejected_frames == 1


def test_oversized_frame_is_rejected_even_with_its_closing_marker() -> None:
    decoder = StreamDecoder(max_frame_bytes=4)
    assert decoder.feed(encode([(0, b"AB")]) + FRAME_SYNC) == []
    assert decoder.rejected_frames == 1


@pytest.mark.parametrize("limit", [3, 262145])
def test_invalid_frame_limit(limit: int) -> None:
    with pytest.raises(InvalidInputError):
        StreamDecoder(limit)


def test_oversized_chunk_is_rejected_without_mutating_decoder() -> None:
    decoder = StreamDecoder()
    decoder.feed(FRAME_SYNC + b"AB")
    with pytest.raises(InvalidInputError):
        decoder.feed(b"x" * 65536)
    assert decoder.buffered_bytes == 2


@given(st.binary(max_size=5000))
def test_arbitrary_streams_remain_bounded(data: bytes) -> None:
    decoder = StreamDecoder(max_frame_bytes=64)
    decoder.feed(FRAME_SYNC)
    for offset in range(0, len(data), 17):
        for frame in decoder.feed(data[offset : offset + 17]):
            assert len(frame) <= 64
            decode_writes(frame)
        assert decoder.buffered_bytes <= 68


def test_memory_last_word_and_sparse_timestamps() -> None:
    assert ExportMemory().last_frame_at is None
    memory = ExportMemory()
    memory.apply(encode([(65534, b"\xfe\xff")]), received_at=0)
    assert memory.observed(65534, 2)
    assert memory.u16(65534) == 65534
    assert memory.u16(65534, mask=0) == 0
    assert memory.oldest_update(65534, 2) == 0
    assert memory.last_frame_at == 0
    assert memory.observed(100, 1) is False
    memory.apply(encode([(100, b"AB")]), received_at=2)
    memory.apply(encode([(102, b"CD")]))
    assert memory.oldest_update(100, 4) is None
    assert memory.string((100, 4)) == "ABCD"


@pytest.mark.parametrize("timestamp", [-1, float("nan"), float("inf")])
def test_bad_timestamp_has_clear_error(timestamp: float) -> None:
    with pytest.raises(InvalidInputError, match=r"^Invalid receive timestamp\.$"):
        ExportMemory().apply(b"", received_at=timestamp)


def test_non_ascii_strings_use_replacement_per_byte() -> None:
    memory = ExportMemory()
    memory.apply(encode([(100, b"\xc3\xa9\x00\x00")]))
    assert memory.string((100, 4)) == "\ufffd\ufffd"


def test_last_word_stream_and_immediate_bad_header_rejection() -> None:
    decoder = StreamDecoder()
    body = encode([(65534, b"AB")], False)
    assert decoder.feed(FRAME_SYNC + body + FRAME_SYNC) == [body]
    for expected in (1, 2):
        assert decoder.feed(b"\x00\x00\x00\x00") == []
        assert decoder.rejected_frames == expected
        decoder.feed(FRAME_SYNC)


def test_decode_rejects_truncation_with_location() -> None:
    with pytest.raises(InvalidInputError, match=r"^Truncated write header at byte 0"):
        decode_writes(b"\x00")
    with pytest.raises(InvalidInputError, match=r"^Write at 0x0000 of 2 bytes overruns"):
        decode_writes(b"\x00\x00\x02\x00")
