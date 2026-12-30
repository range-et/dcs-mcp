def normalize_float32_to_pcm16(samples: Sequence[float], target_peak: float = 0.6, max_gain: float = 10.0) -> bytes:
    if not samples:
        return b''
    peak = max(abs(float(v)) for v in samples)
    gain = min(max_gain, target_peak / peak) if 0.002 < peak < 0.25 else 1.0
    scaled_samples = [max(-1.0, min(1.0, float(v) * gain)) for v in samples]
    ints = [max(-32768, min(32767, round(s * 32767.0))) for s in scaled_samples]
    return struct.pack(f'<{len(ints)}h', *ints)
