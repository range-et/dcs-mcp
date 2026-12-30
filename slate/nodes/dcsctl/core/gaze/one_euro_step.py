def one_euro_step(  # noqa: PLR0913, PLR0917
    state: OneEuroFilterState,
    value: float,
    dt: float,
    min_cutoff: float = 1.2,
    beta: float = 0.04,
    d_cutoff: float = 1.0,
) -> tuple[float, OneEuroFilterState]:
    if not state.initialized:
        return (value, OneEuroFilterState(initialized=True, x_prev=value, dx_prev=0.0))
    if dt <= 0.0:
        return (state.x_prev, state)
    dx = (value - state.x_prev) / dt
    r_d = 2.0 * math.pi * max(d_cutoff, 1e-6) * dt
    a_d = r_d / (r_d + 1.0)
    dx_hat = a_d * dx + (1.0 - a_d) * state.dx_prev
    cutoff = max(min_cutoff, 1e-6) + max(beta, 0.0) * abs(dx_hat)
    r_x = 2.0 * math.pi * cutoff * dt
    a_x = r_x / (r_x + 1.0)
    x_hat = a_x * value + (1.0 - a_x) * state.x_prev
    return (x_hat, OneEuroFilterState(initialized=True, x_prev=x_hat, dx_prev=dx_hat))
