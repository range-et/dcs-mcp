# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict Pydantic models for data crossing a boundary (files, CLI output, adapters).

These models validate *shape* and simple invariants. Whether a valid model describes a
sensible or safe action is decided by core logic and covered by tests.
"""

MAX_SAMPLES = 100_000
"""Upper bound per sample list, so a hostile or corrupt file cannot exhaust memory."""

AXIS_LIMIT = 2**31
"""Logical axis bounds must fit a signed 32-bit HID/DirectInput range."""

Label = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
AxisValue = Annotated[int, Field(ge=-AXIS_LIMIT, le=AXIS_LIMIT - 1)]
