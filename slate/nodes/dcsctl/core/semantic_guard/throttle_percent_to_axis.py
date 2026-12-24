def throttle_percent_to_axis(percent: float) -> float:
    if isinstance(percent, bool):
        raise ValueError("percent must not be a boolean")
    if math.isnan(percent) or math.isinf(percent):
        raise ValueError("percent must be finite")
    if percent < 0.0 or percent > 100.0:
        raise ValueError("percent must be in range [0.0, 100.0]")
    return round(1.0 - 2.0 * (float(percent) / 100.0), 6)
