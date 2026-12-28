def append_telemetry_sample(
    ring: tuple[TelemetrySample, ...],
    sample: TelemetrySample,
    window_s: float = DEFAULT_RING_WINDOW_S,
    max_samples: int = DEFAULT_RING_MAX_SAMPLES,
) -> tuple[TelemetrySample, ...]:
    win = max(1.0, float(window_s))
    cap = max(2, int(max_samples))
    if ring:
        last = ring[-1]
        same = (
            last.context.sim == sample.context.sim
            and last.context.aircraft == sample.context.aircraft
            and last.context.session == sample.context.session
            and sample.timestamp_s >= last.timestamp_s
        )
        base = ring if same else ()
    else:
        base = ()
    cutoff = sample.timestamp_s - win
    kept = [item for item in base if item.timestamp_s >= cutoff]
    kept.append(sample)
    return tuple(kept[-cap:])
