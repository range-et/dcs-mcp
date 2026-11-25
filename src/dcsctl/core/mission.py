# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict public mission-tool arguments. No aircraft procedure or flight policy."""

from typing import Literal

from pydantic import Field, JsonValue

from dcsctl.core.models import StrictModel


class MissionStart(StrictModel):
    mission: str = Field(min_length=1, max_length=2000)


class MissionPause(StrictModel):
    paused: bool


class CommandSearch(StrictModel):
    query: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0, le=20000)


class MissionCommand(StrictModel):
    command_id: str = Field(pattern=r"^[a-f0-9]{20}$")
    value: JsonValue = None
    aircraft: str = Field(min_length=1, max_length=50)
    session: str = Field(min_length=1, max_length=100)
    rationale: str = Field(
        default="",
        max_length=1000,
        description="Brief expected effect and observation motivating this action.",
    )


class MissionWait(StrictModel):
    seconds: float = Field(gt=0, le=15)


class MissionEmpty(StrictModel):
    pass


class FlightAxis(StrictModel):
    command_id: str = Field(pattern=r"^[a-f0-9]{20}$")
    value: float = Field(ge=-1, le=1, allow_inf_nan=False)


class FlightStep(StrictModel):
    aircraft: str = Field(min_length=1, max_length=50)
    session: str = Field(min_length=1, max_length=100)
    axes: list[FlightAxis] = Field(default_factory=list, max_length=4)
    seconds: float = Field(gt=0, le=10, allow_inf_nan=False)
    rationale: str = Field(
        default="",
        max_length=1000,
        description="Brief expected effect and observation motivating this step.",
    )


class MissionFinish(StrictModel):
    outcome: Literal["completed", "failed", "blocked"]
    summary: str = Field(min_length=1, max_length=2000)


class AgentLimits(StrictModel):
    max_steps: int = Field(default=250, ge=1, le=2000)
    max_seconds: float = Field(default=1800, gt=0, le=7200)
    max_response_tokens: int = Field(default=4096, ge=512, le=16000)
    reasoning_effort: Literal["none", "low", "medium", "high"] | None = None
