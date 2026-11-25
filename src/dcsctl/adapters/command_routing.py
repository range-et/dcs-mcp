# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic-first interpretation and shared aircraft-specific, validated dispatch."""

import re
import threading
from collections.abc import Callable
from pathlib import Path

from dcsctl.adapters import (
    catalog_tools,
    command_chat,
    lfm_commands,
    module_commands,
    needle_commands,
)
from dcsctl.adapters.dcs_runtime import bridge_status
from dcsctl.core.aircraft_modules import AFTERBURNING, module_for
from dcsctl.core.chat import ChatSettings
from dcsctl.core.natural_commands import (
    Airbrake,
    Browse,
    CatalogAction,
    Flaps,
    Gear,
    Intent,
    Lights,
    Throttle,
    UncertainIntentError,
    recognize_common,
)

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
    if module_for(aircraft) is None:
        return (
            "No supported aircraft detected. Enter a cockpit before using commands."
            if topic
            else None
        )
    # Capture identity before inference, then check it again before dispatch.
    initial_session = status.get("session", "")
    intent: Intent | str | None
    uncertain = None
    try:
        intent = recognize_common(text)
        if intent is None and settings.local_interpreter == "lfm":
            intent = lfm_commands.recognize(profile, aircraft, text, stop, status)
        elif intent is None and settings.uses_needle:
            intent = needle_commands.recognize(aircraft, text)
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
        and settings.uses_needle
        and settings.local_interpreter != "lfm"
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


def dispatch(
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
    if isinstance(intent, CatalogAction):
        if not settings.commands_enabled:
            return "Enable cockpit commands in Settings to execute."
        return catalog_tools.execute(profile, aircraft, intent, stop, initial_session)
    return module_commands.execute(profile, aircraft, intent, settings, stop, initial_session)
