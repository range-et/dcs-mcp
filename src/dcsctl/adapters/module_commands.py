# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve shared commands through the active module, then use checked executors."""

import threading
import time
from pathlib import Path

from dcsctl.adapters import catalog_actions, native_commands
from dcsctl.adapters.actions import live_session, set_gear
from dcsctl.adapters.dcs_runtime import bridge_status
from dcsctl.core.aircraft_modules import AFTERBURNING, module_for
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import DcsctlError
from dcsctl.core.natural_commands import Airbrake, Flaps, Gear, Lights, Throttle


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
        settings.commands_enabled,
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
    module = module_for(aircraft)
    spec = module.light(intent.kind) if module else None
    if module and module.toggle_lights:
        if spec is None:
            return f"No reviewed {intent.kind} light mapping for {aircraft}. Use commands light."
        name = spec[0]
        if intent.state != "toggle":
            return (
                f"{aircraft} exposes {name} as a toggle/cycle, with no verified current state. "
                f"Say 'toggle {intent.kind.replace('_', ' ')} lights' to change it. "
                "No command sent."
            )
        return _native(profile, aircraft, name, settings, stop, session)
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
        settings.commands_enabled,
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
    module = module_for(aircraft)
    if module is None:
        return f"No command module for {aircraft}. No command sent."
    if intent.setting in ("increase", "decrease"):
        return _mapped_native(
            profile, aircraft, f"throttle.{intent.setting}", settings, stop, session
        )
    matches = [
        b
        for b in native_commands.catalogue(profile, aircraft)
        if b.identifier == module.throttle_axis and b.description == module.throttle_label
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
        settings.commands_enabled,
        stop,
        expected_session=session,
    )


def _mapped_native(  # noqa: PLR0913, PLR0917 - explicit module/execution context
    profile: Path,
    aircraft: str,
    semantic: str,
    settings: ChatSettings,
    stop: threading.Event,
    session: str,
) -> str:
    module = module_for(aircraft)
    name = module.command(semantic) if module else None
    if name is None:
        return f"{aircraft} has no reviewed mapping for {semantic}. No command sent; use commands."
    return _native(profile, aircraft, name, settings, stop, session)


def execute(  # noqa: PLR0913, PLR0917, PLR0911 - dispatch resolved module semantics
    profile: Path,
    aircraft: str,
    intent: Lights | Throttle | Airbrake | Flaps | Gear,
    settings: ChatSettings,
    stop: threading.Event,
    session: str,
) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled before module dispatch.")
    module = module_for(aircraft)
    if module is None:
        return f"No command module for {aircraft}. No command sent."
    if isinstance(intent, Gear):
        if not settings.gear_enabled:
            return (
                f"Proposal only: landing gear {intent.state}. Enable cockpit commands to execute."
            )
        if live_session(profile, aircraft) != session:
            return "Aircraft session changed during recognition. No command sent."
        if module.verified_gear:
            result = set_gear(
                profile, intent.state, True, stop, expected_session=session, aircraft=aircraft
            )
            return (
                f"{aircraft} gear {intent.state}: {result['reason']}; "
                f"confirmed={result['confirmed']}."
            )
        return _mapped_native(profile, aircraft, f"gear.{intent.state}", settings, stop, session)
    if not settings.commands_enabled:
        return "Local command recognized. Enable cockpit commands in Settings to execute."
    if isinstance(intent, Lights):
        return _lights(intent, profile, aircraft, settings, stop, session)
    if isinstance(intent, Throttle):
        return _throttle(intent, profile, aircraft, settings, stop, session)
    semantic = (
        f"airbrake.{intent.state}" if isinstance(intent, Airbrake) else f"flaps.{intent.position}"
    )
    return _mapped_native(profile, aircraft, semantic, settings, stop, session)


def detected_module(profile: str) -> str:
    """Read-only UI detection; never refresh a catalogue or send a bridge command."""
    if not profile:
        return "Aircraft: automatic (configure a DCS profile)"
    root = Path(profile)
    try:
        status_path = root / "dcsctl/status.txt"
        if not status_path.is_file() or time.time() - status_path.stat().st_mtime > 3:
            return "Aircraft: automatic (waiting for fresh simulator status)"
        state = bridge_status(root)
        aircraft = state.get("aircraft", "")
        if not aircraft:
            return "Aircraft: automatic (waiting for a cockpit)"
        module = module_for(aircraft)
        return f"Aircraft: {aircraft} | Module: {module.name if module else 'unsupported'}"
    except (DcsctlError, OSError, ValueError):
        return "Aircraft: automatic (simulator status unavailable)"
