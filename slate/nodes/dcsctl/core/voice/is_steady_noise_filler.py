def is_steady_noise_filler(transcript: str, rms_slices: tuple[float, ...], min_peak_ratio: float = 3.0) -> bool:
    words = transcript.strip().split()
    if not words or len(words) > 3 or len(rms_slices) < 4:
        return False
    ordered = sorted(max(0.0, float(v)) for v in rms_slices)
    p25 = ordered[len(ordered) // 4]
    peak = ordered[-1]
    if p25 <= 0.0015:
        return peak < 0.004
    return peak < min_peak_ratio * p25
