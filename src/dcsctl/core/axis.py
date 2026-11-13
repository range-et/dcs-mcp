# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic axis diagnostics over a recorded sample set.

Values are normalised so the logical range maps to [-1, 1]; 1 is one half-range. All
comparisons use exact fractions so threshold boundaries behave predictably.

The thresholds are provisional engineering defaults, not values documented by Eagle
Dynamics or any controller vendor. They diagnose and recommend; they do not calibrate.
"""

import math
from fractions import Fraction
from statistics import mean

from dcsctl.core.models import AxisRecording, AxisReport, Finding, FindingCode

END_TOLERANCE = Fraction(2, 100)
"""An end of travel counts as reached within 2% of half-range."""

REST_NOISE_LIMIT = Fraction(1, 100)
"""Peak-to-peak movement at rest above 1% of half-range is reported as noise."""

CENTER_OFFSET_LIMIT = Fraction(2, 100)
"""A mean rest position more than 2% of half-range from center is reported."""


def normalize(value: int, logical_min: int, logical_max: int) -> Fraction:
    """Map ``value`` from ``[logical_min, logical_max]`` onto ``[-1, 1]``."""
    return Fraction(2 * (value - logical_min), logical_max - logical_min) - 1


def suggested_deadzone_percent(peak_deviation: Fraction) -> int:
    """Smallest whole percent of half-range that covers ``peak_deviation``.

    Validated recordings keep every value in range, so the result is at most 100.
    """
    return math.ceil(peak_deviation * 100)


def analyze_axis(recording: AxisRecording) -> AxisReport:
    lo, hi = recording.logical_min, recording.logical_max
    sweep = [normalize(v, lo, hi) for v in recording.sweep]
    low, high = min(sweep), max(sweep)

    findings: list[Finding] = []
    if low > -1 + END_TOLERANCE:
        findings.append(Finding(code=FindingCode.LOW_END_NOT_REACHED, value=_out(low)))
    if high < 1 - END_TOLERANCE:
        findings.append(Finding(code=FindingCode.HIGH_END_NOT_REACHED, value=_out(high)))

    peak_to_peak: Fraction | None = None
    center_offset: Fraction | None = None
    peak_deviation: Fraction | None = None
    deadzone: int | None = None
    if recording.rest:
        rest = [normalize(v, lo, hi) for v in recording.rest]
        peak_to_peak = max(rest) - min(rest)
        if peak_to_peak > REST_NOISE_LIMIT:
            findings.append(Finding(code=FindingCode.REST_NOISE, value=_out(peak_to_peak)))
        if recording.self_centering:
            center_offset = mean(rest)
            peak_deviation = max(abs(x) for x in rest)
            deadzone = suggested_deadzone_percent(peak_deviation)
            if abs(center_offset) > CENTER_OFFSET_LIMIT:
                findings.append(Finding(code=FindingCode.CENTER_OFFSET, value=_out(center_offset)))

    return AxisReport(
        device=recording.device,
        axis=recording.axis,
        self_centering=recording.self_centering,
        rest_samples=len(recording.rest),
        sweep_samples=len(recording.sweep),
        sweep_low=_out(low),
        sweep_high=_out(high),
        range_coverage=_out((high - low) / 2),
        rest_peak_to_peak=_opt(peak_to_peak),
        center_offset=_opt(center_offset),
        rest_peak_deviation=_opt(peak_deviation),
        suggested_deadzone_percent=deadzone,
        findings=tuple(findings),
    )


def _out(value: Fraction) -> float:
    return round(float(value), 6)


def _opt(value: Fraction | None) -> float | None:
    return None if value is None else _out(value)
