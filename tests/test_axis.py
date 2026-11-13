# SPDX-License-Identifier: GPL-3.0-or-later
"""Axis diagnostics: exact threshold boundaries plus properties.

Most examples use the logical range 0..200, where each raw unit is exactly 1% of
half-range and 100 is center, so expected values can be worked out by hand.
"""

from fractions import Fraction

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from dcsctl.core.axis import analyze_axis, normalize, suggested_deadzone_percent
from dcsctl.core.models import AXIS_LIMIT, AxisRecording, AxisReport, FindingCode


def recording(
    sweep: tuple[int, ...],
    rest: tuple[int, ...] = (),
    *,
    lo: int = 0,
    hi: int = 200,
    self_centering: bool = False,
) -> AxisRecording:
    return AxisRecording(
        schema_version=1,
        device="synthetic",
        axis="X",
        logical_min=lo,
        logical_max=hi,
        self_centering=self_centering,
        rest=rest,
        sweep=sweep,
    )


def codes(report: AxisReport) -> list[FindingCode]:
    return [f.code for f in report.findings]


@pytest.mark.parametrize(
    ("value", "lo", "hi", "expected"),
    [
        (0, 0, 200, Fraction(-1)),
        (200, 0, 200, Fraction(1)),
        (150, 0, 200, Fraction(1, 2)),
        (-32768, -32768, 32767, Fraction(-1)),
        (0, -32768, 32767, Fraction(1, 65535)),
        (10, 10, 13, Fraction(-1)),
        (11, 10, 13, Fraction(-1, 3)),
    ],
)
def test_normalize_maps_logical_range_onto_unit_interval(
    value: int, lo: int, hi: int, expected: Fraction
) -> None:
    assert normalize(value, lo, hi) == expected


@pytest.mark.parametrize(
    ("low_sample", "high_sample", "expected"),
    [
        (2, 198, []),  # exactly at the 2% tolerance: reached
        (3, 198, [FindingCode.LOW_END_NOT_REACHED]),
        (2, 197, [FindingCode.HIGH_END_NOT_REACHED]),
        (3, 197, [FindingCode.LOW_END_NOT_REACHED, FindingCode.HIGH_END_NOT_REACHED]),
    ],
)
def test_end_of_travel_tolerance_boundary(
    low_sample: int, high_sample: int, expected: list[FindingCode]
) -> None:
    report = analyze_axis(recording((100, high_sample, low_sample)))
    assert codes(report) == expected


def test_end_findings_report_the_observed_extreme() -> None:
    report = analyze_axis(recording((40, 130)))
    assert [(f.code, f.value) for f in report.findings] == [
        (FindingCode.LOW_END_NOT_REACHED, -0.6),
        (FindingCode.HIGH_END_NOT_REACHED, 0.3),
    ]
    assert (report.sweep_low, report.sweep_high, report.range_coverage) == (-0.6, 0.3, 0.45)


@pytest.mark.parametrize(
    ("rest", "noisy"),
    [((100, 101), False), ((100, 102), True), ((150, 151, 152), True)],
)
def test_rest_noise_boundary(rest: tuple[int, ...], noisy: bool) -> None:
    report = analyze_axis(recording((0, 200), rest))
    assert (FindingCode.REST_NOISE in codes(report)) is noisy


def test_non_centering_axis_reports_noise_but_no_center_or_deadzone() -> None:
    report = analyze_axis(recording((0, 200), (150, 153)))
    assert report.rest_peak_to_peak == 0.03
    assert [(f.code, f.value) for f in report.findings] == [(FindingCode.REST_NOISE, 0.03)]
    assert (report.center_offset, report.rest_peak_deviation) == (None, None)
    assert report.suggested_deadzone_percent is None


def test_axis_without_rest_samples_reports_no_rest_statistics() -> None:
    report = analyze_axis(recording((0, 200)))
    assert report.rest_samples == 0
    assert report.rest_peak_to_peak is None
    assert report.findings == ()


@pytest.mark.parametrize(
    ("rest", "offset", "flagged"),
    [
        ((102, 102), 0.02, False),
        ((103, 103), 0.03, True),
        ((98, 98), -0.02, False),
        ((97, 97), -0.03, True),
        ((100, 104), 0.02, False),  # mean, not the extreme
    ],
)
def test_center_offset_boundary(rest: tuple[int, ...], offset: float, flagged: bool) -> None:
    report = analyze_axis(recording((0, 200), rest, self_centering=True))
    assert report.center_offset == offset
    assert (FindingCode.CENTER_OFFSET in codes(report)) is flagged


def test_center_offset_finding_carries_signed_mean() -> None:
    report = analyze_axis(recording((0, 200), (96, 96, 96), self_centering=True))
    assert [(f.code, f.value) for f in report.findings] == [(FindingCode.CENTER_OFFSET, -0.04)]


def test_self_centering_report_on_asymmetric_rest() -> None:
    report = analyze_axis(recording((0, 200), (99, 100, 104), self_centering=True))
    assert report.rest_samples == 3
    assert report.sweep_samples == 2
    assert report.rest_peak_to_peak == 0.05
    assert report.center_offset == 0.01
    assert report.rest_peak_deviation == 0.04
    assert report.suggested_deadzone_percent == 4


@pytest.mark.parametrize(
    ("peak", "expected"),
    [
        (Fraction(0), 0),
        (Fraction(3, 100), 3),
        (Fraction(31, 1000), 4),
        (Fraction(1, 10**9), 1),
        (Fraction(1), 100),
    ],
)
def test_suggested_deadzone_rounds_up_to_whole_percent(peak: Fraction, expected: int) -> None:
    assert suggested_deadzone_percent(peak) == expected


def test_reported_values_are_rounded_to_six_places() -> None:
    report = analyze_axis(recording((1, 3), lo=0, hi=3))
    assert report.sweep_low == -0.333333


@st.composite
def recordings(draw: st.DrawFn, *, self_centering: bool | None = None) -> AxisRecording:
    lo = draw(st.integers(-AXIS_LIMIT, AXIS_LIMIT - 2))
    hi = draw(st.integers(lo + 1, min(lo + 2**20, AXIS_LIMIT - 1)))
    values = st.integers(lo, hi)
    centering = draw(st.booleans()) if self_centering is None else self_centering
    rest = draw(st.lists(values, min_size=1 if centering else 0, max_size=20))
    sweep = draw(st.lists(values, min_size=1, max_size=20))
    return recording(tuple(sweep), tuple(rest), lo=lo, hi=hi, self_centering=centering)


def _mirror(r: AxisRecording) -> AxisRecording:
    def flip(values: tuple[int, ...]) -> tuple[int, ...]:
        return tuple(r.logical_min + r.logical_max - v for v in values)

    return r.model_copy(update={"rest": flip(r.rest), "sweep": flip(r.sweep)})


_SWAP = {
    FindingCode.LOW_END_NOT_REACHED: FindingCode.HIGH_END_NOT_REACHED,
    FindingCode.HIGH_END_NOT_REACHED: FindingCode.LOW_END_NOT_REACHED,
}


@given(recordings())
def test_inverting_an_axis_mirrors_its_report(r: AxisRecording) -> None:
    a, b = analyze_axis(r), analyze_axis(_mirror(r))
    assert (b.sweep_low, b.sweep_high) == (-a.sweep_high, -a.sweep_low)
    assert b.range_coverage == a.range_coverage
    assert b.rest_peak_to_peak == a.rest_peak_to_peak
    assert b.rest_peak_deviation == a.rest_peak_deviation
    assert b.suggested_deadzone_percent == a.suggested_deadzone_percent
    assert b.center_offset == (None if a.center_offset is None else -a.center_offset)
    assert sorted(codes(b)) == sorted(_SWAP.get(c, c) for c in codes(a))


@given(recordings(), st.integers(-(2**20), 2**20))
def test_shifting_the_logical_range_changes_nothing(r: AxisRecording, shift: int) -> None:
    assume(-AXIS_LIMIT <= r.logical_min + shift <= r.logical_max + shift < AXIS_LIMIT)
    shifted = r.model_copy(
        update={
            "logical_min": r.logical_min + shift,
            "logical_max": r.logical_max + shift,
            "rest": tuple(v + shift for v in r.rest),
            "sweep": tuple(v + shift for v in r.sweep),
        }
    )
    assert analyze_axis(shifted) == analyze_axis(r)


@given(recordings(self_centering=True))
def test_suggested_deadzone_covers_every_rest_sample(r: AxisRecording) -> None:
    report = analyze_axis(r)
    assert report.suggested_deadzone_percent is not None
    deadzone = Fraction(report.suggested_deadzone_percent, 100)
    deviations = [abs(normalize(v, r.logical_min, r.logical_max)) for v in r.rest]
    assert all(d <= deadzone for d in deviations)
    assert 0 <= report.suggested_deadzone_percent <= 100
    # Minimal: one percent less would leave at least one rest sample outside.
    assert report.suggested_deadzone_percent == 0 or max(deviations) > deadzone - Fraction(1, 100)


@given(recordings())
def test_report_ranges_are_bounded(r: AxisRecording) -> None:
    report = analyze_axis(r)
    assert -1 <= report.sweep_low <= report.sweep_high <= 1
    assert 0 <= report.range_coverage <= 1
