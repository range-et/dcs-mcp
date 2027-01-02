def compute_rms_profile(samples: Sequence[float], slices: int = 20) -> tuple[float, ...]:
    if not samples or slices <= 0:
        return ()
    n = len(samples)
    count = min(slices, n)
    result: list[float] = []
    for i in range(count):
        start = (i * n) // count
        end = ((i + 1) * n) // count
        seg = samples[start:end]
        result.append(math.sqrt(sum(v * v for v in seg) / len(seg)))
    return tuple(result)
