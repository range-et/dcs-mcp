class AxisReport(StrictModel):
    """Axis diagnostics. Normalised values use half-range units: the range is [-1, 1]."""

    device: str
    axis: str
    self_centering: bool
    rest_samples: int
    sweep_samples: int
    sweep_low: float
    sweep_high: float
    range_coverage: float
    rest_peak_to_peak: float | None
    center_offset: float | None
    rest_peak_deviation: float | None
    suggested_deadzone_percent: int | None
    """Percent of half-range covering observed rest deviation. Mapping this onto DCS
    Axis Tune deadzone semantics has not been verified."""
    findings: tuple[Finding, ...]
