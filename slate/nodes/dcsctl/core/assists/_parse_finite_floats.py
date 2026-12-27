def _parse_finite_floats(status: dict[str, str], keys: tuple[str, ...]) -> dict[str, float]:
    nums: dict[str, float] = {}
    for k in keys:
        raw = status.get(k, '')
        if raw:
            with contextlib.suppress(ValueError):
                v = float(raw)
                if math.isfinite(v):
                    nums[k] = v
    return nums
