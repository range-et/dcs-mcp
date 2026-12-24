def compute_rms_pcm16(pcm16: bytes) -> float:
    """Compute root-mean-square amplitude of little-endian 16-bit mono PCM audio."""
    usable = len(pcm16) - (len(pcm16) % SAMPLE_WIDTH_BYTES)
    if usable == 0:
        return 0.0
    total = 0.0
    count = 0
    for (sample,) in struct.iter_unpack("<h", pcm16[:usable]):
        total += float(sample * sample)
        count += 1
    return math.sqrt(total / count)
