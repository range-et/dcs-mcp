# SPDX-License-Identifier: GPL-3.0-or-later
"""Boundary validation of recorded axis files."""

import json
import re
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from dcsctl.core.models import AXIS_LIMIT, MAX_SAMPLES, AxisRecording

VALID: dict[str, Any] = {
    "schema_version": 1,
    "device": "Synthetic stick",
    "axis": "X",
    "logical_min": 0,
    "logical_max": 1023,
    "self_centering": True,
    "rest": [511, 512],
    "sweep": [0, 1023],
}


def parse(**changes: Any) -> AxisRecording:
    return AxisRecording.model_validate_json(json.dumps(VALID | changes))


def test_valid_recording_parses() -> None:
    assert parse().sweep == (0, 1023)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"schema_version": 2}, "Input should be 1"),
        ({"unexpected": True}, "Extra inputs are not permitted"),
        ({"logical_min": 1023}, "logical_max must be greater"),
        ({"logical_max": -1}, "logical_max must be greater"),
        ({"logical_max": AXIS_LIMIT}, "less than or equal to"),
        ({"sweep": []}, "at least 1 item"),
        ({"sweep": [0, 1024]}, "sweep[1]=1024 is outside [0, 1023]"),
        ({"rest": [-1]}, "rest[0]=-1 is outside"),
        ({"rest": []}, "need rest samples"),
        ({"sweep": [0.5]}, "valid integer"),
        ({"sweep": ["7"]}, "valid integer"),
        ({"sweep": [True]}, "valid integer"),
        ({"self_centering": "yes"}, "valid boolean"),
        ({"device": ""}, "at least 1 character"),
        ({"device": "   "}, "at least 1 character"),
        ({"axis": "x" * 201}, "at most 200 characters"),
        ({"sweep": [0] * (MAX_SAMPLES + 1)}, "at most 100000 items"),
    ],
)
def test_invalid_recordings_are_rejected(changes: dict[str, Any], reason: str) -> None:
    with pytest.raises(ValidationError, match=re.escape(reason)):
        parse(**changes)


def test_non_finite_json_numbers_are_rejected() -> None:
    raw = json.dumps(VALID).replace('"sweep": [0, 1023]', '"sweep": [NaN]')
    with pytest.raises(ValidationError):
        AxisRecording.model_validate_json(raw)


def test_non_centering_axis_may_omit_rest() -> None:
    data = {k: v for k, v in VALID.items() if k != "rest"} | {"self_centering": False}
    assert AxisRecording.model_validate_json(json.dumps(data)).rest == ()


@given(
    st.integers(-AXIS_LIMIT, AXIS_LIMIT - 2).flatmap(
        lambda lo: st.tuples(st.just(lo), st.integers(lo + 1, AXIS_LIMIT - 1))
    ),
    st.integers(1, 2**40),
    st.booleans(),
)
def test_any_out_of_range_sample_is_rejected(
    bounds: tuple[int, int], distance: int, below: bool
) -> None:
    lo, hi = bounds
    outside = lo - distance if below else hi + distance
    with pytest.raises(ValidationError):
        parse(logical_min=lo, logical_max=hi, rest=[lo], sweep=[hi, outside])
