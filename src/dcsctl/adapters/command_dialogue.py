# SPDX-License-Identifier: GPL-3.0-or-later
"""Short-lived, chat-local clarification and explicit confirmation state."""

import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from dcsctl.adapters import command_routing
from dcsctl.adapters.chat_store import ChatStore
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
)

TTL = 120.0
LIMIT = 200


@dataclass(frozen=True)
class Pending:
    intent: Intent
    aircraft: str
    session: str
    expires: float
    question: str
    group: bool = False


_pending: dict[tuple[str, str], Pending] = {}
_lock = threading.Lock()


def _key(store: ChatStore, chat: str) -> tuple[str, str]:
    return str(store.path.resolve()), chat


def _remember(key: tuple[str, str], pending: Pending) -> str:
    with _lock:
        expired = [k for k, value in _pending.items() if value.expires <= time.monotonic()]
        for item in expired:
            del _pending[item]
        if len(_pending) >= LIMIT:
            del _pending[next(iter(_pending))]
        _pending[key] = pending
    return pending.question


def review(  # noqa: PLR0913, PLR0917, PLR0911 - grounded proposal review with chat identity
    store: ChatStore,
    chat: str,
    intent: Intent,
    aircraft: str,
    session: str,
    uncertain: bool,
) -> str | None:
    """Uncertain calls can ask for confirmation; they cannot execute here."""
    if isinstance(intent, Browse):
        return None
    if isinstance(intent, CatalogAction) and re.search(
        r"on\s*/\s*off|open\s*/\s*close|toggle", intent.label, re.I
    ):
        uncertain = True
    key = _key(store, chat)
    if isinstance(intent, Lights) and intent.kind == "unspecified":
        question = (
            f"Which lights should I switch {intent.state}? Reply navigation lights, "
            "anti-collision lights, landing lights, taxi lights, or cockpit lights. "
            "No command sent."
        )
        return _remember(
            key, Pending(intent, aircraft, session, time.monotonic() + TTL, question, group=True)
        )
    module = module_for(aircraft)
    if isinstance(intent, Lights) and module and module.toggle_lights:
        if module.light(intent.kind) is None:
            return f"No reviewed {intent.kind} light control for {aircraft}. Use commands light."
        if intent.state != "toggle":
            intent = Lights(kind=intent.kind, state="toggle")
            question = (
                f"{aircraft} only exposes this light as a toggle/cycle; I cannot verify on/off. "
                f"Toggle {intent.kind.replace('_', ' ')} lights now? Reply yes or no. "
                "No command sent."
            )
            return _remember(
                key, Pending(intent, aircraft, session, time.monotonic() + TTL, question)
            )
    if isinstance(intent, Throttle) and "afterburner" in intent.setting:
        if aircraft not in AFTERBURNING:
            return f"{aircraft} has no afterburner. No command sent."
        if intent.setting == "afterburner":
            intent = Throttle(setting="full_afterburner")
            uncertain = True
    if not uncertain:
        return None
    description = describe(intent)
    question = f"{description}? Reply yes or no. No command sent."
    return _remember(key, Pending(intent, aircraft, session, time.monotonic() + TTL, question))


def describe(intent: Lights | Throttle | Airbrake | Flaps | Gear | CatalogAction) -> str:
    if isinstance(intent, CatalogAction):
        value = f" with value {intent.value}" if intent.value is not None else ""
        return f"Use {intent.label}{value} (aircraft effect not verified)"
    if isinstance(intent, Lights):
        return f"Set {intent.kind.replace('_', ' ')} lights to {intent.state}"
    if isinstance(intent, Throttle):
        return {
            "maximum": "Set both throttles to maximum",
            "full_afterburner": "Set both throttles to maximum (full afterburner)",
            "afterburner": "Set both throttles to maximum (full afterburner)",
            "afterburner_off": "Request afterburner off (no verified detent mapping available)",
            "idle": "Set both throttles to idle",
            "increase": "Increase throttle by one step",
            "decrease": "Decrease throttle by one step",
        }[intent.setting]
    if isinstance(intent, Gear):
        return f"Set landing gear {intent.state}"
    if isinstance(intent, Airbrake):
        return f"{intent.state.title()} the airbrake"
    return f"Set flaps to {intent.position}"


def handle(  # noqa: PLR0911 - consume, clarify, cancel, expire or execute once
    store: ChatStore, chat: str, text: str, stop: threading.Event
) -> str | None:
    key = _key(store, chat)
    answer = " ".join(text.lower().strip(" .!").split())
    confirmation = answer in ("yes", "yes please", "confirm", "do it")
    cancellation = answer in ("no", "cancel", "never mind", "nevermind")
    with _lock:
        pending = _pending.pop(key, None)
    if pending is None:
        return (
            "There is no pending action to confirm. Please name the action."
            if confirmation
            else None
        )
    if cancellation:
        return "Cancelled. No command sent."
    if stop.is_set():
        raise InterruptedError("Confirmation cancelled.")
    settings: ChatSettings = store.settings()
    if settings.router == "relay" or not settings.dcs_dir:
        return "Command routing changed. Please repeat the action. No command sent."
    if time.monotonic() >= pending.expires:
        return "That confirmation expired. Please repeat the action. No command sent."
    status = bridge_status(Path(settings.dcs_dir))
    if (status.get("aircraft"), status.get("session")) != (pending.aircraft, pending.session):
        return "Aircraft session changed. Please repeat the action. No command sent."
    if pending.group:
        group = re.fullmatch(
            r"(navigation|nav|anti[- ]collision|landing|taxi|cockpit|wing|tail)(?: lights?)?",
            answer,
        )
        if group is not None:
            kind = group[1].replace("-", "_").replace(" ", "_")
            kind = "navigation" if kind == "nav" else kind
            intent = Lights.model_validate(
                {"kind": kind, "state": pending.intent.model_dump()["state"]}
            )
            return review(store, chat, intent, pending.aircraft, pending.session, True)
        if confirmation:
            return _remember(key, pending)
        return None
    if not confirmation:
        return None
    if status.get("paused") == "true":
        _remember(key, pending)
        return "The simulation is paused. Unpause, then reply yes to confirm. No command sent."
    return command_routing.dispatch(
        settings, pending.intent, stop, pending.aircraft, pending.session
    )
