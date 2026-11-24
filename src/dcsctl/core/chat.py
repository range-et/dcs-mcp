# SPDX-License-Identifier: GPL-3.0-or-later
"""Chat boundary models. Proposals never authorize or execute cockpit actions."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from dcsctl.core.models import StrictModel

ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class Proposal(StrictModel):
    action: Literal["landing_gear"]
    state: Literal["up", "down"]


class ChatSettings(StrictModel):
    backend: Literal["relay", "openrouter"] = "relay"
    router: Literal["relay", "deterministic", "needle"] = "relay"
    cloud_model: str = Field(default="openrouter/free", max_length=200)
    dcs_dir: str = Field(default="", max_length=1000)
    allow_gear: bool = False
    allow_commands: bool = False


def deterministic_proposal(text: str) -> Proposal | None:
    """Exact phrases only; no inference, negation handling or live actions."""
    phrases = {
        "gear up": "up",
        "landing gear up": "up",
        "raise landing gear": "up",
        "gear down": "down",
        "landing gear down": "down",
        "lower landing gear": "down",
    }
    state = phrases.get(" ".join(text.lower().split()))
    if state == "up":
        return Proposal(action="landing_gear", state="up")
    if state == "down":
        return Proposal(action="landing_gear", state="down")
    return None
