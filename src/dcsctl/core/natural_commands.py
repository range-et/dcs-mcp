# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed semantic requests from the local model, independent of aircraft command IDs."""

from typing import Literal

from pydantic import Field

from dcsctl.core.models import StrictModel


class Lights(StrictModel):
    kind: Literal[
        "unspecified", "navigation", "anti_collision", "landing", "taxi", "cockpit", "wing", "tail"
    ]
    state: Literal["on", "off", "toggle", "dim", "bright"]


class Throttle(StrictModel):
    setting: Literal[
        "maximum",
        "idle",
        "increase",
        "decrease",
        "afterburner",
        "full_afterburner",
        "afterburner_off",
    ]


class Airbrake(StrictModel):
    state: Literal["extend", "retract"]


class Flaps(StrictModel):
    position: Literal["up", "landing"]


class Gear(StrictModel):
    state: Literal["up", "down"]


class Browse(StrictModel):
    query: str = Field(max_length=160)


class CatalogAction(StrictModel):
    """An installed tool resolves its identity; the model only supplies its value."""

    source: Literal["native", "axis", "bios", "jester"]
    identifier: str = Field(pattern=r"^[A-Za-z0-9_.-]+$", max_length=200)
    interface: str = Field(max_length=100)
    value: str | int | float | None = None
    label: str = Field(max_length=1000)
