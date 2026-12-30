def step_halo_transition(
    prev: HaloTransitionState,
    target: HaloVisual,
    dt_s: float,
    duration_s: float = 0.5,
) -> tuple[HaloVisual, HaloTransitionState]:
    if not target.visible:
        return (
            HaloVisual(visible=False, state="hidden", rgb=NEUTRAL_RGB, opacity=0.0),
            HaloTransitionState(),
        )
    if duration_s <= 0.0:
        snapped = HaloTransitionState(
            shown_state=target.state,
            shown_rgb=target.rgb,
            shown_opacity=target.opacity,
            from_state=target.state,
            from_rgb=target.rgb,
            from_opacity=target.opacity,
            to_state=target.state,
            to_rgb=target.rgb,
            progress=1.0,
        )
        return (target, snapped)
    if target.state != prev.to_state or target.rgb != prev.to_rgb:
        from_state, from_rgb, from_opacity = prev.shown_state, prev.shown_rgb, prev.shown_opacity
        p0 = 0.5 if (prev.shown_state == "hidden" or prev.shown_opacity <= 1e-4) else 0.0
    else:
        from_state, from_rgb, from_opacity, p0 = (
            prev.from_state,
            prev.from_rgb,
            prev.from_opacity,
            prev.progress,
        )
    p = min(1.0, p0 + max(0.0, dt_s) / duration_s)
    if p < 0.5:
        ease = 0.5 * (1.0 + math.cos(math.pi * (p * 2.0)))
        cur_state, cur_rgb, cur_op = from_state, from_rgb, from_opacity * ease
    elif p < 1.0:
        ease = 0.5 * (1.0 - math.cos(math.pi * ((p - 0.5) * 2.0)))
        cur_state, cur_rgb, cur_op = target.state, target.rgb, target.opacity * ease
    else:
        cur_state, cur_rgb, cur_op = target.state, target.rgb, target.opacity
    cur_op = max(0.0, min(1.0, cur_op))
    vis = HaloVisual(visible=True, state=cur_state, rgb=cur_rgb, opacity=cur_op)
    nxt = HaloTransitionState(
        shown_state=cur_state,
        shown_rgb=cur_rgb,
        shown_opacity=cur_op,
        from_state=from_state,
        from_rgb=from_rgb,
        from_opacity=from_opacity,
        to_state=target.state,
        to_rgb=target.rgb,
        progress=p,
    )
    return (vis, nxt)
