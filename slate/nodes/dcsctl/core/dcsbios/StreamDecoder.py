class StreamDecoder:
    """Bounded incremental framing for the DCS-BIOS export protocol.

    Upstream reserves four 0x55 bytes for synchronization, including inside payloads.
    Ignore pre-sync bytes; commit a whole update only at the following sync so partial
    strings cannot escape. An unfinished final frame is deliberately not published.
    UDP loss/reordering that still forms valid records is not detectable by this wire
    protocol. Framing is not proof of a complete or fresh aircraft snapshot.
    """
