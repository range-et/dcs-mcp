class Finding(StrictModel):
    code: FindingCode
    value: float
    """The measurement that triggered the finding, in half-range units."""
