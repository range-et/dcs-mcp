# SPDX-License-Identifier: GPL-3.0-or-later
"""Local language interpretation followed by aircraft-specific, validated dispatch."""

import importlib
import json
import math
import os
import re
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from dcsctl.adapters import catalog_actions, catalog_tools, command_chat, native_commands
from dcsctl.adapters.actions import live_session, set_gear
from dcsctl.adapters.dcs_runtime import bridge_status
from dcsctl.core.chat import ChatSettings
from dcsctl.core.natural_commands import (
    Airbrake,
    Browse,
    CatalogAction,
    Flaps,
    Gear,
    Lights,
    Throttle,
)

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
TOPICS = re.compile(
    r"\b(light\w*|afterburn\w*|burners?|thrott\w*|gear|flaps?|airbrake|speedbrake|"
    r"speed brake|comm?ands?|commads|comands|controls?)\b",
    re.I,
)
INFORMATION = re.compile(
    r"^(?:(?:please|briefly|can you|could you)\s+)*"
    r"(what|why|how|explain|describe|tell me|do you know)\b",
    re.I,
)
CONDITIONAL = re.compile(r"\b(not|never|don['\u2019]?t|do not|without|unless|if)\b", re.I)
AFTERBURNING = (
    frozenset({"F-15C", "Su-27", "Su-33", "J-11A", "MiG-29A", "MiG-29G", "MiG-29S"})
    | native_commands.F14
)


class UncertainIntentError(ValueError):
    """A valid model proposal that may be clarified, but must never be executed."""

    def __init__(self, intent: Intent) -> None:
        super().__init__("Local model was uncertain")
        self.intent = intent


def clarification(intent: Intent | None, aircraft: str) -> str:
    if isinstance(intent, Lights) and intent.kind == "unspecified":
        return (
            "Which lights do you mean: navigation, anti-collision, landing/taxi, or cockpit? "
            "No command sent."
        )
    if isinstance(intent, Throttle) and "afterburner" in intent.setting:
        if aircraft not in AFTERBURNING:
            return f"{aircraft} has no afterburner. No command sent."
        return (
            "Do you mean maximum throttle/full afterburner, or reducing power? "
            "Please specify the throttle setting. No command sent."
        )
    return (
        "I'm not sure which action you mean. Please name the control and desired state "
        "(for example, navigation lights or full throttle). "
        "Use commands <word> to browse. No command sent."
    )


@lru_cache(maxsize=16)
def _client(aircraft: str) -> Any:
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    module = importlib.import_module("cactus")
    tools = [
        {"name": name, "description": description, "parameters": MODELS[name].model_json_schema()}
        for name, description in DESCRIPTIONS.items()
    ]
    return module.Cactus(
        tools=tools,
        auto_date=False,
        stateless=True,
        system=f"You interpret requests for a {aircraft} flight simulator. "
        "Call tools for requested actions or control listings, not questions or explanations. "
        "Do not invent missing arguments. Do not execute anything. Use only the supplied tools.",
    )


def recognize(aircraft: str, text: str) -> Intent | None:
    """Pass the user's actual language to Needle; model output is only a typed proposal."""
    result = _client(aircraft).complete(text)
    if not isinstance(result, dict):
        raise ValueError("Invalid local model response")
    confidence = result.get("confidence")
    if (
        result.get("success") is not True
        or not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not math.isfinite(confidence)
        or not 0.1 <= confidence <= 1
        or result.get("suppressed_calls")
        or not isinstance(result.get("validation", {}), dict)
        or any(result.get("validation", {}).values())
    ):
        raise ValueError("Local model was uncertain")
    calls = result.get("function_calls", [])
    if calls == []:
        return None
    if result.get("type") != "call" or not isinstance(calls, list) or len(calls) != 1:
        raise ValueError("One command at a time is supported")
    call = calls[0]
    if (
        not isinstance(call, dict)
        or not isinstance(call.get("name"), str)
        or call["name"] not in MODELS
    ):
        raise ValueError("Unknown local tool")
    arguments = call.get("arguments")
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    intent = MODELS[call["name"]].model_validate(arguments)
    if confidence < 0.75:
        raise UncertainIntentError(intent)
    return intent


def _native(  # noqa: PLR0913, PLR0917 - explicit executor context and session guard
    profile: Path,
    aircraft: str,
    name: str,
    settings: ChatSettings,
    stop: threading.Event,
    session: str,
) -> str:
    matches = [b for b in native_commands.catalogue(profile, aircraft) if b.description == name]
    if len(matches) != 1:
        return (
            f"{aircraft} has no unique installed mapping for {name}. No command sent; use commands."
        )
    binding = matches[0]
    if binding.unavailable:
        return f"{name} is unavailable: {binding.unavailable}. No command sent."
    return native_commands.execute(
        profile,
        aircraft,
        binding.identifier,
        settings.allow_commands,
        stop,
        expected_session=session,
    )


def _lights(  # noqa: PLR0913, PLR0917, PLR0911 - audited aircraft-specific cases
    intent: Lights,
    profile: Path,
    aircraft: str,
    settings: ChatSettings,
    stop: threading.Event,
    session: str,
) -> str:
    if intent.kind == "unspecified":
        return (
            "Which lights? Navigation, anti-collision, landing/taxi, cockpit, wing or tail? "
            "Use commands light to see this aircraft's controls. No command sent."
        )
    if aircraft in native_commands.FC3:
        names = {
            "navigation": "Navigation lights",
            "anti_collision": "Anti-collision lights",
            "landing": "Gear Light Near/Far/Off",
        }
        name = names.get(intent.kind)
        if name is None:
            return f"No reviewed {intent.kind} light mapping for {aircraft}. Use commands light."
        if intent.state != "toggle":
            return (
                f"{aircraft} exposes {name} as a toggle/cycle, with no verified current state. "
                f"Say 'toggle {intent.kind.replace('_', ' ')} lights' to change it. "
                "No command sent."
            )
        return _native(profile, aircraft, name, settings, stop, session)
    # These states are audited from the installed module definitions, not guessed from max_value.
    maps = (
        {
            "taxi": ("PLT_TAXI_LIGHT", 0, 1),
            "anti_collision": ("PLT_ANTICOL_LIGHT", 0, 1),
            "wing": ("PLT_POS_LIGHT_WING", 1, 2),
            "tail": ("PLT_POS_LIGHT_TAIL", 1, 2),
        }
        if aircraft in native_commands.F14
        else {
            "landing": ("LANDING_LIGHT", 0, 1),
            "cockpit": ("COCKPIT_LIGHTS", 0, 65535),
            "wing": ("WING_LTS", 1, 2),
            "tail": ("TAIL_LTS", 1, 2),
        }
    )
    spec = maps.get(intent.kind)
    if spec is None:
        return (
            f"Specify a supported light group for {aircraft}; use commands light. No command sent."
        )
    identifier, off, on = spec
    if intent.state == "toggle":
        return "Use an explicit light state (on/off/dim/bright) for this switch. No command sent."
    if intent.state == "dim" and off != 1:
        return "This light has no reviewed dim setting. Use on or off. No command sent."
    value = off if intent.state == "off" else 0 if intent.state == "dim" else on
    # command_chat and the BIOS executor revalidate installed interfaces, bounds and live identity.
    return _bios(profile, aircraft, identifier, value, settings, stop, session)


def _bios(  # noqa: PLR0913, PLR0917 - explicit executor context and session guard
    profile: Path,
    aircraft: str,
    identifier: str,
    value: int,
    settings: ChatSettings,
    stop: threading.Event,
    session: str,
) -> str:
    result = catalog_actions.execute(
        profile,
        aircraft,
        identifier,
        "set_state",
        value,
        settings.allow_commands,
        stop,
        expected_session=session,
    )
    return f"{aircraft} {identifier}: {result['verification']}."


def _throttle(  # noqa: PLR0913, PLR0917, PLR0911 - audited throttle cases
    intent: Throttle,
    profile: Path,
    aircraft: str,
    settings: ChatSettings,
    stop: threading.Event,
    session: str,
) -> str:
    if "afterburner" in intent.setting and aircraft not in AFTERBURNING:
        return f"{aircraft} has no afterburner. No command sent."
    if intent.setting == "afterburner":
        return (
            f"{aircraft}: afterburner follows throttle position, not a generic on/off switch. "
            "If you mean maximum power, say 'full afterburner' or 'full throttle'. No command sent."
        )
    if intent.setting == "afterburner_off":
        return (
            "I have no verified military-power detent mapping for this aircraft. "
            "Reduce the throttle manually; I won't guess an afterburner-off value. No command sent."
        )
    if aircraft not in native_commands.FC3:
        return (
            f"Natural-language throttle control is not mapped for {aircraft} yet. No command sent."
        )
    if intent.setting in ("increase", "decrease"):
        name = "Throttle Step Up" if intent.setting == "increase" else "Throttle Step Down"
        return _native(profile, aircraft, name, settings, stop, session)
    matches = [
        b
        for b in native_commands.catalogue(profile, aircraft)
        if b.identifier == "axis_a2004cdnil" and b.description == "Throttle Both"
    ]
    if len(matches) != 1 or matches[0].unavailable:
        return "The installed both-engine throttle axis is unavailable. No command sent."
    # DCS Scripts/Export.lua documents inverted thrust: -1 maximum, +1 minimum.
    value = -1.0 if intent.setting in ("maximum", "full_afterburner") else 1.0
    return native_commands.execute_axis(
        profile,
        aircraft,
        matches[0].identifier,
        value,
        settings.allow_commands,
        stop,
        expected_session=session,
    )


def reply(  # noqa: PLR0911, PLR0912, PLR0913 - interpretation, fallback and review stages
    settings: ChatSettings,
    text: str,
    stop: threading.Event,
    *,
    fallback: Callable[[str, str], Intent | str | None] | None = None,
    review: Callable[[Intent, str, str, bool], str | None] | None = None,
    full_catalogue: bool = False,
) -> str | None:
    """Interpret free phrasing locally; keep ambiguity, unsupported actions and failures local."""
    if not settings.dcs_dir or INFORMATION.match(text.strip()):
        return None
    topic = TOPICS.search(text)
    if CONDITIONAL.search(text):
        return (
            "No command sent: please give one unconditional positive instruction."
            if topic
            else None
        )
    profile = Path(settings.dcs_dir)
    status = bridge_status(profile)
    aircraft = status.get("aircraft", "")
    if aircraft not in native_commands.SUPPORTED:
        return "Select a supported aircraft before using local commands." if topic else None
    # Capture identity before inference, then check it again before dispatch.
    initial_session = status.get("session", "")
    intent: Intent | str | None
    uncertain = None
    try:
        intent = recognize(aircraft, text)
    except UncertainIntentError as exc:
        uncertain = exc.intent
        intent = None
    except (
        ImportError,
        ValueError,
        RuntimeError,
        OSError,
        AttributeError,
        TypeError,
    ):
        intent = None
    # Preserve semantic state handling for known systems; use the full installed
    # catalogue for every other control, even when it has no hand-written keyword.
    if (
        full_catalogue
        and intent is None
        and (uncertain is None or isinstance(uncertain, Browse))
        and not stop.is_set()
    ):
        try:
            found = catalog_tools.recognize(profile, aircraft, text)
            if found is not None:
                action, needs_confirmation = found
                if needs_confirmation:
                    uncertain = action
                else:
                    intent = action
        except (ImportError, ValueError, RuntimeError, OSError, AttributeError, TypeError):
            pass
    if intent is None and fallback is not None and not stop.is_set():
        intent = fallback(aircraft, text)
    if stop.is_set():
        raise InterruptedError("Command cancelled during local recognition.")
    proposal = (
        intent
        if isinstance(intent, (Lights, Throttle, Airbrake, Flaps, Gear, Browse, CatalogAction))
        else uncertain
    )
    if proposal is not None and review is not None:
        reviewed = review(
            proposal, aircraft, initial_session, intent is None or isinstance(intent, str)
        )
        if reviewed is not None:
            return reviewed
    if isinstance(intent, str):
        return intent
    if intent is None:
        return clarification(uncertain, aircraft) if topic else None
    return dispatch(settings, intent, stop, aircraft, initial_session)


def dispatch(  # noqa: PLR0911 - separate permission and aircraft dispatch paths
    settings: ChatSettings,
    intent: Intent,
    stop: threading.Event,
    aircraft: str,
    initial_session: str,
) -> str:
    """Dispatch a validated proposal with the session captured before interpretation."""
    if stop.is_set():
        raise InterruptedError("Command cancelled before dispatch.")
    profile = Path(settings.dcs_dir)
    if isinstance(intent, Browse):
        return command_chat.listing(profile, aircraft, intent.query)
    if isinstance(intent, Gear):
        # Preserve the established verified gear path and its separate opt-in.
        if not settings.allow_gear:
            return (
                f"Proposal only (needle): landing gear {intent.state}. "
                "Enable gear commands to execute."
            )
        session = live_session(profile, aircraft)
        if session != initial_session:
            return "Aircraft session changed during recognition. No command sent."
        if aircraft not in native_commands.FC3:
            return (
                "Use the installed gear control from commands gear for this aircraft. "
                "No command sent."
            )
        result = set_gear(
            profile, intent.state, True, stop, expected_session=session, aircraft=aircraft
        )
        return (
            f"{aircraft} gear {intent.state}: {result['reason']}; confirmed={result['confirmed']}."
        )
    if not settings.allow_commands:
        return "Local command recognized. Enable aircraft commands in Settings to execute."
    if isinstance(intent, CatalogAction):
        return catalog_tools.execute(profile, aircraft, intent, stop, initial_session)
    # Clarifications are useful even while paused, but never bypass the executor's live guards.
    session = initial_session
    if isinstance(intent, Lights):
        return _lights(intent, profile, aircraft, settings, stop, session)
    if isinstance(intent, Throttle):
        return _throttle(intent, profile, aircraft, settings, stop, session)
    if isinstance(intent, Airbrake):
        name = "Airbrake On" if intent.state == "extend" else "Airbrake Off"
    else:
        name = "Flaps Up" if intent.position == "up" else "Flaps Landing Position"
    return _native(profile, aircraft, name, settings, stop, session)
