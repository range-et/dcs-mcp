# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared semantic intents and deterministic recognition, independent of aircraft command IDs."""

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


type Intent = Lights | Throttle | Airbrake | Flaps | Gear | Browse | CatalogAction

MODELS: dict[str, type[Intent]] = {
    "set_lights": Lights,
    "set_throttle": Throttle,
    "set_airbrake": Airbrake,
    "set_flaps": Flaps,
    "landing_gear": Gear,
    "list_commands": Browse,
}
DESCRIPTIONS = {
    "set_lights": "Control aircraft lights. For generic 'lights on' use kind unspecified. "
    "Navigation means position lights. Preserve on/off versus toggle; never substitute toggle.",
    "set_throttle": "Change both engine throttles. Full throttle means maximum. "
    "Full/maximum afterburner means full_afterburner. Bare 'afterburner' or 'afterburner on' "
    "means afterburner (needs clarification). "
    "Afterburner off means afterburner_off. Idle, increase and decrease are separate settings.",
    "set_airbrake": "Extend/retract the aircraft airbrake/speed brake. On/out/open means extend; "
    "off/in/close means retract.",
    "set_flaps": "Raise flaps (up) or lower flaps to landing position (landing).",
    "landing_gear": "Raise or lower landing gear. Retract means up; extend means down.",
    "list_commands": "Browse available aircraft controls. 'commands gear', 'show light controls', "
    "'commads gear' mean query gear or light. An empty query lists all controls. Never execute.",
}


class UncertainIntentError(ValueError):
    """A valid model proposal that may be clarified, but must never be executed."""

    def __init__(self, intent: Intent) -> None:
        super().__init__("Local model was uncertain")
        self.intent = intent


def _common_phrases() -> dict[str, Intent]:  # noqa: PLR0912 - finite phrase table
    phrases: dict[str, Intent] = {}
    for state, verb in (("up", "raise"), ("down", "lower")):
        for noun in ("gear", "landing gear"):
            for phrase in (f"{noun} {state}", f"{verb} {noun}"):
                phrases[phrase] = Gear.model_validate({"state": state})
    for names, kind in (
        (("navigation", "nav", "position"), "navigation"),
        (("anti-collision", "anti collision"), "anti_collision"),
        (("landing",), "landing"),
        (("taxi",), "taxi"),
        (("cockpit",), "cockpit"),
        (("wing",), "wing"),
        (("tail",), "tail"),
        (("", "all"), "unspecified"),
    ):
        for name in names:
            noun = f"{name} lights".strip()
            for state in ("on", "off", "dim", "bright", "toggle"):
                intent = Lights.model_validate({"kind": kind, "state": state})
                phrases[f"{noun} {state}"] = intent
                phrases[f"{state} {noun}"] = intent
                phrases[f"set {noun} to {state}"] = intent
            for state in ("on", "off"):
                for verb in ("turn", "switch"):
                    phrases[f"{verb} {noun} {state}"] = phrases[f"{noun} {state}"]
                    phrases[f"{verb} {state} {noun}"] = phrases[f"{noun} {state}"]
    for setting, throttle_names in (
        ("maximum", ("full throttle", "maximum throttle", "throttle full", "throttle maximum")),
        ("idle", ("idle throttle", "throttle idle", "set throttle to idle")),
        ("increase", ("increase throttle",)),
        ("decrease", ("decrease throttle",)),
        ("afterburner", ("afterburner", "afterburner on")),
        ("afterburner_off", ("afterburner off",)),
        ("full_afterburner", ("full afterburner", "maximum afterburner")),
    ):
        for name in throttle_names:
            phrases[name] = Throttle.model_validate({"setting": setting})
    for noun in ("airbrake", "speedbrake", "speed brake"):
        for state, words in (
            ("extend", ("extend", "out", "on")),
            ("retract", ("retract", "in", "off")),
        ):
            for word in words:
                airbrake = Airbrake.model_validate({"state": state})
                phrases[f"{noun} {word}"] = airbrake
                phrases[f"{word} {noun}"] = airbrake
    for word, position in (("up", "up"), ("down", "landing"), ("landing", "landing")):
        phrases[f"flaps {word}"] = Flaps.model_validate({"position": position})
    phrases["raise flaps"] = Flaps(position="up")
    phrases["lower flaps"] = Flaps(position="landing")
    phrases["show commands"] = Browse(query="")
    return phrases


_COMMON_PHRASES = _common_phrases()


def recognize_common(text: str) -> Intent | None:
    """Match a complete bounded phrase; never strip negation or infer missing values."""
    normalized = " ".join(text.lower().strip().rstrip(".!").split())
    intent = _COMMON_PHRASES.get(normalized)
    return intent.model_copy() if intent is not None else None
