class AxisRecording(StrictModel):
    """Driver-reported values for one axis, recorded in two phases.

    ``rest``: hands off (self-centering axes) or held still (throttles, sliders).
    ``sweep``: the control moved slowly through its whole physical travel.
    """

    schema_version: Literal[1]
    device: Label
    axis: Label
    logical_min: AxisValue
    logical_max: AxisValue
    self_centering: bool
    rest: tuple[int, ...] = Field(default=(), max_length=MAX_SAMPLES)
    sweep: tuple[int, ...] = Field(min_length=1, max_length=MAX_SAMPLES)
