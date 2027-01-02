class HaloVisual(StrictModel):
    visible: bool
    state: HaloState
    rgb: tuple[int, int, int]
    opacity: float
