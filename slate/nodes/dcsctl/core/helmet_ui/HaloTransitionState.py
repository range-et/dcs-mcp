class HaloTransitionState(StrictModel):
    shown_state: HaloState = "hidden"
    shown_rgb: tuple[int, int, int] = NEUTRAL_RGB
    shown_opacity: float = 0.0
    from_state: HaloState = "hidden"
    from_rgb: tuple[int, int, int] = NEUTRAL_RGB
    from_opacity: float = 0.0
    to_state: HaloState = "hidden"
    to_rgb: tuple[int, int, int] = NEUTRAL_RGB
    progress: float = 1.0
