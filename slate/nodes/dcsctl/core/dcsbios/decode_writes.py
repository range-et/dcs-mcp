# CommonData HDG_DEG, u16 masked with 0x01FF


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
