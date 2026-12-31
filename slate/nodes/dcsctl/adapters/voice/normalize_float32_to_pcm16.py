def normalize_float32_to_pcm16(samples: Sequence[float], target_peak: float = 0.6, max_gain: float = 10.0) -> bytes:
    if not samples:
        return b""
    vals = [float(v) for v in samples]
    if len(vals) >= 32:
        prev_x = vals[0]
        prev_y = 0.0
        filtered: list[float] = []
        for x in vals:
            y = 0.9695 * (prev_y + x - prev_x)
            filtered.append(y)
            prev_x, prev_y = x, y
        vals = filtered
        rms = math.sqrt(sum(v * v for v in vals) / len(vals))
        gain = min(max_gain, 0.12 / rms) if rms > 0.0045 else 1.0
        scaled_samples = [
            math.tanh(v * gain) if gain != 1.0 else max(-1.0, min(1.0, v)) for v in vals
        ]
    else:
        peak = max(abs(v) for v in vals)
        gain = min(max_gain, target_peak / peak) if 0.002 < peak < 0.25 else 1.0
        scaled_samples = [max(-1.0, min(1.0, v * gain)) for v in vals]
    ints = [max(-32768, min(32767, round(s * 32767.0))) for s in scaled_samples]
    return struct.pack(f"<{len(ints)}h", *ints)
