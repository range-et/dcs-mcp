def compute_halo_visual(inputs: HelmetUiInputs) -> HaloVisual:
    if not is_halo_visible(inputs):
        return HaloVisual(visible=False, state="hidden", rgb=NEUTRAL_RGB, opacity=0.0)
    if inputs.missile_launch or inputs.radar_lock or inputs.hostile_in_gaze:
        freq_hz = 1.8 if inputs.missile_launch else 1.0
        peak = 0.20 if inputs.missile_launch else 0.18
        wave = 0.5 * (1.0 - math.cos(2.0 * math.pi * freq_hz * inputs.now_s))
        opacity = max(0.0, min(1.0, peak * wave))
        return HaloVisual(visible=True, state="alert", rgb=ALERT_RGB, opacity=opacity)
    if inputs.caution_warn:
        wave = 0.5 * (1.0 - math.cos(2.0 * math.pi * 0.6 * inputs.now_s))
        opacity = max(0.0, min(1.0, 0.16 * wave))
        return HaloVisual(visible=True, state="warn", rgb=WARN_RGB, opacity=opacity)
    if inputs.voice_active:
        rms = max(0.0, min(1.0, inputs.voice_rms))
        opacity = max(0.0, min(1.0, 0.12 + 0.06 * rms))
        return HaloVisual(visible=True, state="voice", rgb=VOICE_RGB, opacity=opacity)
    return HaloVisual(visible=True, state="neutral", rgb=NEUTRAL_RGB, opacity=0.12)
