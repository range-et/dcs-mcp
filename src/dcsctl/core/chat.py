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
    router: Literal["catalogue", "relay", "deterministic", "needle"] = "catalogue"
    local_interpreter: Literal["none", "needle", "lfm"] = "none"
    cloud_model: str = Field(default="openrouter/free", max_length=200)
    dcs_dir: str = Field(default="", max_length=1000)
    cockpit_commands: bool | None = None
    debug_execution: bool = False
    allow_gear: bool = False
    allow_commands: bool = False

    @property
    def commands_enabled(self) -> bool:
        return self.allow_commands if self.cockpit_commands is None else self.cockpit_commands

    @property
    def gear_enabled(self) -> bool:
        return self.allow_gear if self.cockpit_commands is None else self.cockpit_commands

    @property
    def uses_needle(self) -> bool:
        """Legacy Needle routing retains its provider until settings are changed."""
        return self.router == "needle" or self.local_interpreter == "needle"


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
