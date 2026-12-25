def apply_radio_filter_pcm(pcm: bytes, sample_rate: int = 22050) -> bytes:
    if sample_rate <= 0:
        raise ValueError('sample_rate must be positive.')
    if len(pcm) < 2:
        return pcm
    usable = len(pcm) - (len(pcm) % 2)
    samples = array.array('h')
    samples.frombytes(pcm[:usable])
    dt = 1.0 / float(sample_rate)
    rc_hp = 1.0 / (2.0 * math.pi * 300.0)
    a_hp = rc_hp / (rc_hp + dt)
    rc_lp = 1.0 / (2.0 * math.pi * 3000.0)
    a_lp = dt / (rc_lp + dt)
    prev_x = 0.0
    prev_hp = 0.0
    prev_lp = 0.0
    out = array.array('h')
    for raw in samples:
        x = raw / 32768.0
        hp = a_hp * (prev_hp + x - prev_x)
        prev_x = x
        prev_hp = hp
        lp = prev_lp + a_lp * (hp - prev_lp)
        prev_lp = lp
        shaped = math.tanh(lp * 2.2) * 0.85
        out.append(max(-32767, min(32767, int(shaped * 32767.0))))
    return out.tobytes()
