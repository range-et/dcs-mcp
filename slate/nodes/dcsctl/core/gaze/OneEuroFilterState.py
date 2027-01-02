class OneEuroFilterState(StrictModel):
    initialized: bool = False
    x_prev: float = 0.0
    dx_prev: float = 0.0
