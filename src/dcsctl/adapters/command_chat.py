# SPDX-License-Identifier: GPL-3.0-or-later
"""Grounded catalogue syntax: no fuzzy execution and no cloud-generated tool calls."""

import re
import threading
from pathlib import Path

from dcsctl.adapters import bios, catalog_actions, native_commands
from dcsctl.adapters.actions import live_session, set_gear
from dcsctl.adapters.dcs_runtime import bridge_status
from dcsctl.core.bios_catalog import BiosControl
from dcsctl.core.chat import ChatSettings, deterministic_proposal
from dcsctl.core.errors import DcsctlError, InvalidInputError


def normalized(text: str) -> str:
    return " ".join(text.lower().replace("_", " ").split())


def _control(controls: tuple[BiosControl, ...], name: str) -> BiosControl:
    matches = [
        c
        for c in controls
        if c.inputs and normalized(name) in (normalized(c.identifier), normalized(c.description))
    ]
    if len(matches) != 1:
        raise InvalidInputError("Use an exact, unique control name or ID from 'commands'.")
    return matches[0]


def _native_lines(dcs_dir: Path, aircraft: str) -> list[str]:
    lines = []
    for c in native_commands.catalogue(dcs_dir, aircraft):
        suffix = f" [unavailable: {c.unavailable}]" if c.unavailable else ""
        prefix = "axis" if c.identifier.startswith("axis_") else "do"
        value = " <value -1..1>" if prefix == "axis" else ""
        lines.append(f"{prefix} {c.description}{value}{suffix}")
    return lines


def listing(dcs_dir: Path, aircraft: str, query: str = "") -> str:
    lines: list[str] = []
    if aircraft in native_commands.FC3:
        lines.extend(_native_lines(dcs_dir, aircraft))
    elif aircraft in catalog_actions.AIRCRAFT:
        catalog = bios.load_catalog(bios.definitions(dcs_dir), aircraft)
        for control in catalog.controls:
            if control.inputs:
                interfaces = ", ".join(
                    i.interface
                    + (
                        f" 0..{i.max_value}"
                        if i.max_value is not None
                        else f" {i.argument}"
                        if i.argument
                        else ""
                    )
                    for i in control.inputs
                )
                lines.append(f"{control.identifier}: {control.description} ({interfaces})")
        if aircraft in native_commands.F14:
            lines.extend(
                f"jester {c.description.removeprefix('Jester ')} <value -1..1>"
                for c in native_commands.jester_catalogue(aircraft)
            )
        try:
            lines.extend(_native_lines(dcs_dir, aircraft))
        except (DcsctlError, OSError):
            lines.append(
                "Native keys/axes require a running updated DCS bridge; BIOS catalogue available."
            )
    else:
        raise InvalidInputError("Select an FC3, P-51D/TF-51D or F-14 aircraft.")
    filtered = [line for line in lines if normalized(query) in normalized(line)]
    return (
        f"{aircraft}: {len(filtered)} matching commands. Showing first 20.\n"
        + "\n".join(filtered[:20])
        + "\nFilter: commands <word>. Use set <ID> to <number>, increase/decrease <ID>, "
        "press <ID>, toggle <ID>, or command <ID> <interface> <argument>. "
        "Native: do <exact name>, axis <exact name> <value -1..1>. "
        "Jester values use Heatblur's encoded command units."
    )


def _bios_request(
    controls: tuple[BiosControl, ...], text: str
) -> tuple[BiosControl, str, str] | None:
    direct = re.fullmatch(
        r"command ([A-Za-z0-9_]+) "
        r"(set_state|variable_step|fixed_step|action|set_string|press) (.{1,128})",
        text,
        re.I,
    )
    if direct:
        return _control(controls, direct[1]), direct[2].lower(), direct[3]
    setting = re.fullmatch(r"set (.+) to ([+-]?[0-9]{1,5})", text, re.I)
    if setting:
        return _control(controls, setting[1]), "set_state", setting[2]
    action = re.fullmatch(r"(increase|decrease|press|toggle) (.+)", text, re.I)
    if action:
        verb = action[1].lower()
        interface, value = {
            "increase": ("fixed_step", "INC"),
            "decrease": ("fixed_step", "DEC"),
            "press": ("press", "1"),
            "toggle": ("action", "TOGGLE"),
        }[verb]
        return _control(controls, action[2]), interface, value
    return None


def try_reply(  # noqa: PLR0911, PLR0912, PLR0915 - explicit local dispatch branches
    settings: ChatSettings, text: str, stop: threading.Event
) -> str | None:
    """Return None for ordinary conversation; explicit malformed commands fail locally."""
    words = text.strip().split(maxsplit=1)
    verb = words[0].lower() if words else ""
    if re.match(r"^do (you|we|I)\b", text, re.I):
        return None
    if verb == "set" and not re.fullmatch(r"set .+ to [+-]?[0-9]{1,5}", text, re.I):
        return None
    explicit = verb in {
        "commands",
        "command",
        "set",
        "increase",
        "decrease",
        "press",
        "toggle",
        "do",
        "jester",
        "axis",
    }
    if not settings.dcs_dir:
        if explicit:
            raise InvalidInputError("Configure the DCS Saved Games profile in Settings.")
        return None
    profile = Path(settings.dcs_dir)
    aircraft = bridge_status(profile).get("aircraft", "")
    gear = deterministic_proposal(text)
    if gear and (aircraft in ("", "F-15C") or settings.router == "relay"):
        return None  # Let the shared semantic route handle verified gear commands.
    if verb == "commands":
        query = words[1] if len(words) > 1 else ""
        for name in sorted(catalog_actions.AIRCRAFT | native_commands.FC3, key=len, reverse=True):
            if query == name or query.startswith(name + " "):
                aircraft, query = name, query[len(name) :].strip()
                break
        return listing(profile, aircraft, query)
    if not explicit and not gear:
        return None
    if not settings.commands_enabled:
        return (
            "Command execution is disabled. Enable aircraft commands in Settings; "
            "use 'commands' to browse."
        )
    if stop.is_set():
        raise InterruptedError("Command cancelled before dispatch.")
    session = live_session(profile, aircraft)
    if verb == "axis":
        match = re.fullmatch(r"axis (.+) (-?[0-9]+(?:\.[0-9]+)?)", text, re.I)
        if not match:
            raise InvalidInputError("Use axis <exact name> <value -1..1>.")
        choices = [
            c
            for c in native_commands.catalogue(profile, aircraft)
            if c.identifier.startswith("axis_")
            and normalized(match[1]) in (normalized(c.description), normalized(c.identifier))
        ]
        if len(choices) != 1:
            raise InvalidInputError("Unknown or ambiguous axis name.")
        return native_commands.execute_axis(
            profile,
            aircraft,
            choices[0].identifier,
            float(match[2]),
            True,
            stop,
            expected_session=session,
        )
    if gear and aircraft in native_commands.FC3:
        result = set_gear(
            profile, gear.state, True, stop, expected_session=session, aircraft=aircraft
        )
        return f"{aircraft} gear {gear.state}: {result['reason']}; confirmed={result['confirmed']}."
    if verb == "jester":
        match = re.fullmatch(r"jester (.+) (-?[0-9]+(?:\.[0-9]+)?)", text, re.I)
        if not match:
            raise InvalidInputError(
                "Use jester <exact name or ID> <value -1..1>; commands jester lists names."
            )
        choices = [
            c
            for c in native_commands.jester_catalogue(aircraft)
            if normalized(match[1])
            in (
                normalized(c.description),
                normalized(c.description.removeprefix("Jester ")),
                c.identifier,
            )
        ]
        if len(choices) != 1:
            raise InvalidInputError("Jester command name is unknown or ambiguous.")
        return native_commands.execute_jester(
            profile,
            aircraft,
            choices[0].identifier,
            float(match[2]),
            True,
            stop,
            expected_session=session,
        )
    if aircraft in native_commands.FC3 or verb == "do":
        name = words[1] if verb == "do" and len(words) > 1 else text
        choices = [
            c
            for c in native_commands.catalogue(profile, aircraft)
            if normalized(name) in (normalized(c.description), normalized(c.identifier))
        ]
        if len(choices) != 1:
            raise InvalidInputError("Use do <exact native command name> from 'commands'.")
        return native_commands.execute(
            profile, aircraft, choices[0].identifier, True, stop, expected_session=session
        )
    catalog = bios.load_catalog(bios.definitions(profile), aircraft)
    request = _bios_request(catalog.controls, text)
    if request is None:
        raise InvalidInputError(
            "Use a command from 'commands'; this phrase has no reviewed mapping."
        )
    control, interface, argument = request
    result = catalog_actions.execute(
        profile,
        aircraft,
        control.identifier,
        interface,
        argument,
        True,
        stop,
        expected_session=session,
    )
    verification = str(result["verification"])
    release = (
        " Release command sent; physical release unverified." if result["release_sent"] else ""
    )
    return f"{control.description}: {verification}.{release}"
