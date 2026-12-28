def synthesize_mic_click_pcm(sample_rate: int = 22050, kind: str = "in") -> bytes:
    if sample_rate <= 0:
        raise ValueError('sample_rate must be positive.')
    count = max(16, int(sample_rate * 0.025))
    f0 = 1650.0 if kind == 'in' else 1150.0
    f1 = 2250.0 if kind == 'in' else 820.0
    out = array.array('h')
    for i in range(count):
        t = i / float(count)
        freq = f0 + (f1 - f0) * t
        env = math.sin(math.pi * t) ** 1.5
        val = math.sin(2.0 * math.pi * freq * (i / float(sample_rate))) * env * 0.32
        out.append(max(-32767, min(32767, int(val * 32767.0))))
    return out.tobytes()
