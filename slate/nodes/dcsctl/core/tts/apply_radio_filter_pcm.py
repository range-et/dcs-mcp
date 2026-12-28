def apply_radio_filter_pcm(
    pcm: bytes,
    sample_rate: int = 22050,
    *,
    profile: str = "intercom",
    gain: float = 1.0,
) -> bytes:
    if sample_rate <= 0:
        raise ValueError('sample_rate must be positive.')
    if len(pcm) < 2:
        return pcm
    usable = len(pcm) - (len(pcm) % 2)
    samples = array.array('h')
    samples.frombytes(pcm[:usable])
    prof = profile.strip().lower()
    g = max(0.25, min(3.0, float(gain)))
    dt = 1.0 / float(sample_rate)
    hp_hz, lp_hz = (300.0, 3000.0) if prof == 'vhf' else (
        (120.0, 7000.0) if prof == 'clean' else (350.0, 4500.0)
    )
    rc_hp = 1.0 / (2.0 * math.pi * hp_hz)
    a_hp = rc_hp / (rc_hp + dt)
    rc_lp = 1.0 / (2.0 * math.pi * lp_hz)
    a_lp = dt / (rc_lp + dt)
    prev_x = prev_hp = prev_lp = 0.0
    buf: list[float] = []
    sq_sum = 0.0
    for raw in samples:
        x = raw / 32768.0
        hp = a_hp * (prev_hp + x - prev_x)
        prev_x = x
        prev_hp = hp
        lp = prev_lp + a_lp * (hp - prev_lp)
        prev_lp = lp
        val = x if prof == 'clean' else lp
        buf.append(val)
        sq_sum += val * val
    rms = math.sqrt(sq_sum / len(buf)) if buf else 0.0
    norm = min(4.0, 0.24 / rms) if rms > 1e-4 else 1.0
    drive = norm * g * (1.35 if prof == 'vhf' else 1.15)
    out = array.array('h')
    for v in buf:
        shaped = math.tanh(v * drive) * 0.92
        out.append(max(-32767, min(32767, int(shaped * 32767.0))))
    return out.tobytes()
