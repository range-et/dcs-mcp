# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict Pydantic models for data crossing a boundary (files, CLI output, adapters).

These models validate *shape* and simple invariants. Whether a valid model describes a
sensible or safe action is decided by core logic and covered by tests.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_SAMPLES = 100_000
"""Upper bound per sample list, so a hostile or corrupt file cannot exhaust memory."""

AXIS_LIMIT = 2**31
"""Logical axis bounds must fit a signed 32-bit HID/DirectInput range."""

Label = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
AxisValue = Annotated[int, Field(ge=-AXIS_LIMIT, le=AXIS_LIMIT - 1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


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

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        if self.logical_max <= self.logical_min:
            raise ValueError("logical_max must be greater than logical_min")
        for name, values in (("rest", self.rest), ("sweep", self.sweep)):
            for index, value in enumerate(values):
                if not self.logical_min <= value <= self.logical_max:
                    raise ValueError(
                        f"{name}[{index}]={value} is outside "
                        f"[{self.logical_min}, {self.logical_max}]"
                    )
        if self.self_centering and not self.rest:
            raise ValueError("self-centering axes need rest samples to assess the center")
        return self


class FindingCode(StrEnum):
    LOW_END_NOT_REACHED = "low_end_not_reached"
    HIGH_END_NOT_REACHED = "high_end_not_reached"
    REST_NOISE = "rest_noise"
    CENTER_OFFSET = "center_offset"


class Finding(StrictModel):
    code: FindingCode
    value: float
    """The measurement that triggered the finding, in half-range units."""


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


class DcsUserDir(StrictModel):
    """A DCS Saved Games directory such as ``DCS`` or ``DCS.openbeta``."""

    name: str
    path: str
    has_input_config: bool
    input_profiles: tuple[str, ...]
    """Subdirectory names under ``Config/Input`` (for example aircraft profiles)."""
