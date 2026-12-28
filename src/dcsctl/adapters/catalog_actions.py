# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed BIOS command interfaces, bounded execution, and honest position evidence."""

import math
import re
import socket
import threading
import time
from pathlib import Path

from pydantic import JsonValue

from dcsctl.adapters import bios
from dcsctl.adapters.actions import _action_lock, live_session
from dcsctl.adapters.bios_mirror import get_mirror
from dcsctl.adapters.dcs_runtime import bridge_status, read_dcsbios
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError

_DEFAULT_READ_DCSBIOS = read_dcsbios

AIRCRAFT = frozenset(
    {
        "P-51D",
        "P-51D-30-NA",
        "TF-51D",
        "F-14A-135-GR",
        "F-14B",
        "F-14BU",
        "FA-18C_hornet",
        "F-16C_50",
        "A-4E-C",
        "F-22A",
    }
)
INTERFACES = frozenset({"set_state", "variable_step", "fixed_step", "action", "set_string"})


def _load(dcs_dir: Path, aircraft: str) -> BiosCatalog:
    if aircraft not in AIRCRAFT:
        raise InvalidInputError(
            "Aircraft is not in the P-51/TF-51/F-14/FA-18C/F-16C/A-4E-C/F-22A command allowlist."
        )
    return bios.load_catalog(bios.definitions(dcs_dir), aircraft)


def _momentary(control: BiosControl) -> bool:
    label = f"{control.identifier} {control.description}".lower()
    if "cover" in label:
        return False
    return (
        control.control_type in ("push_button", "momentary", "spring_loaded")
        or bool(re.search(r"\b(button|push|momentary|spring)\b|_btn_|_button", label))
        or control.identifier == "STARTER"
    )


def _seat(control: BiosControl) -> str:
    if control.identifier.startswith("RIO_"):
        return "RIO control; active seat availability unverified"
    if control.identifier.startswith("PLT_"):
        return "pilot control; active seat availability unverified"
    return "seat not declared by installed definition"


def catalogue(dcs_dir: Path, aircraft: str) -> dict[str, JsonValue]:
    catalog = _load(dcs_dir, aircraft)
    controls: list[JsonValue] = []
    for control in catalog.controls:
        if not control.inputs:
            continue
        controls.append(
            {
                "identifier": control.identifier,
                "description": control.description,
                "category": control.category,
                "module": control.module,
                "control_type": control.control_type,
                "seat": _seat(control),
                "inputs": [i.model_dump(mode="json") for i in control.inputs],
                "wrappers": ["press 1 (150ms then release0)"]
                if any(i.interface == "set_state" and i.max_value == 1 for i in control.inputs)
                else [],
                "outputs": [o.model_dump(mode="json") for o in control.outputs],
                "momentary_policy": "conservative potential-momentary match; use press 1 wrapper"
                if _momentary(control)
                else "single command; no automatic retry",
            }
        )
    return {
        "aircraft": aircraft,
        "provider": "installed-dcs-bios",
        "controls": controls,
        "count": len(controls),
        "definition_hashes": dict(catalog.definition_hashes),
        "capability": "advertised inputs; live availability depends on aircraft/seat/export",
        "jester": "No Jester authority inferred from RIO controls; only advertised identifiers.",
        "verification": "control position only when equal input/output ranges are declared",
    }


def _argument(spec: BiosInput, argument: str | int) -> str:
    interface = spec.interface
    if interface in ("set_state", "variable_step"):
        if type(argument) is int:
            value = argument
        elif isinstance(argument, str) and re.fullmatch(r"[+-]?[0-9]{1,5}", argument):
            value = int(argument)
        else:
            raise InvalidInputError("This interface requires an integer argument.")
        if spec.max_value is None:
            raise InvalidInputError("Installed interface does not declare an integer bound.")
        lower = -spec.max_value if interface == "variable_step" else 0
        if not lower <= value <= spec.max_value:
            raise InvalidInputError("Command argument is outside the installed interface bounds.")
        return f"{value:+d}" if interface == "variable_step" else str(value)
    if not isinstance(argument, str):
        raise InvalidInputError("This interface requires an exact text argument.")
    if interface == "fixed_step" and argument in ("INC", "DEC"):
        return argument
    if (
        interface == "action"
        and argument == spec.argument
        and re.fullmatch(r"[ -~]{1,100}", argument)
    ):
        return argument
    if interface == "set_string" and re.fullmatch(r"[ -~]{1,128}", argument):
        return argument
    raise InvalidInputError("Unsupported interface or invalid single-line argument.")


def _command(
    control: BiosControl, interface: str, argument: str | int
) -> tuple[str, bool, BiosInput]:
    if interface == "press":
        binary_specs = [
            i for i in control.inputs if i.interface == "set_state" and i.max_value == 1
        ]
        if not binary_specs or type(argument) is bool or argument not in (1, "1"):
            raise InvalidInputError("press 1 requires a declared binary set_state interface.")
        return "1", True, binary_specs[0]
    specs = [item for item in control.inputs if item.interface == interface]
    matches: list[tuple[str, BiosInput]] = []
    for spec in specs:
        try:
            matches.append((_argument(spec, argument), spec))
        except InvalidInputError:
            continue
    if not matches:
        raise InvalidInputError("Argument does not match an advertised control interface.")
    wire, spec = matches[0]
    pulse = _momentary(control)
    if pulse:
        binary = any(i.interface == "set_state" and i.max_value == 1 for i in control.inputs)
        explicit = control.control_type in ("push_button", "momentary", "spring_loaded")
        if not binary or interface != "set_state" or (wire != "0" and not explicit):
            raise InvalidInputError(
                "Potential momentary control requires press 1 wrapper or set_state 0 release."
            )
        pulse = wire == "1"
    return wire, pulse, spec


def _output(control: BiosControl, spec: BiosInput, pulse: bool) -> BiosOutput | None:
    if spec.interface != "set_state" or pulse or spec.max_value is None:
        return None
    mask_width = (1 << spec.max_value.bit_length()) - 1
    matched = [
        o
        for o in control.outputs
        if o.type == "integer"
        and o.max_value == spec.max_value
        and (o.mask >> o.shift_by) == mask_width
        and o.mask == (mask_width << o.shift_by)
    ]
    return matched[0] if len(matched) == 1 else None


def _send(identifier: str, wire: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(f"{identifier} {wire}\n".encode("ascii"), ("127.0.0.1", 7778))


def _session(dcs_dir: Path, aircraft: str, expected: str, stop: threading.Event) -> None:
    if stop.is_set():
        raise InterruptedError("Command cancelled before sending.")
    if live_session(dcs_dir, aircraft) != expected:
        raise InvalidInputError("Aircraft session changed; no new command sent.")


def _verified_send(  # noqa: PLR0913, PLR0917 - explicit observation and session context
    dcs_dir: Path,
    catalog: BiosCatalog,
    control: BiosControl,
    output: BiosOutput,
    wire: str,
    session: str,
    stop: threading.Event,
    seconds: float,
    result: dict[str, JsonValue],
) -> None:
    name = catalog.control("_ACFT_NAME")
    if name is None or not name.outputs:
        raise InvalidInputError("Cannot verify command without aircraft identity observation.")
    use_mirror = read_dcsbios is _DEFAULT_READ_DCSBIOS
    name_output = name.outputs[0]
    name_len = min(len(catalog.aircraft) + 1, name_output.max_length)
    name_max_age = 3.0 if use_mirror else 1.0
    sent_at: float | None = None
    first_live_name_at: float | None = None
    delta_grace = min(0.4, seconds * 0.2)
    target = int(wire)

    def observe(memory: ExportMemory) -> bool:
        nonlocal sent_at, first_live_name_at
        if stop.is_set():
            return True
        current = output.read(memory)
        updated = memory.oldest_update(output.address, 2)
        name_updated = memory.oldest_update(name_output.address, name_len)
        now = time.monotonic()
        frame_at = memory.last_frame_at
        stale_frame = use_mirror and (frame_at is None or now - frame_at > 1.5)
        stale_name = (
            name_output.read(memory) != catalog.aircraft
            or name_updated is None
            or now - name_updated > name_max_age
        )
        stale_ctrl = (not use_mirror) and updated is not None and now - updated > 1.0
        if stale_frame or stale_name or stale_ctrl:
            return False
        if sent_at is None:
            if updated is None or type(current) is not int:
                first_live_name_at = now if first_live_name_at is None else first_live_name_at
                if now - first_live_name_at >= delta_grace:
                    _session(dcs_dir, catalog.aircraft, session, stop)
                    sent_at = now
                    _send(control.identifier, wire)
                    result["sent"] = True
                    result["verification"] = (
                        "sent after live aircraft match; control position unverified on delta stream"
                    )
                return False
            _session(dcs_dir, catalog.aircraft, session, stop)
            result["before"] = current
            if current == target:
                result.update(
                    confirmed=True,
                    observed=current,
                    verification="control already at requested position",
                )
                return True
            sent_at = now
            _send(control.identifier, wire)
            result["sent"] = True
        elif updated is not None and updated > sent_at and current == target:
            result.update(
                confirmed=True,
                observed=current,
                verification="fresh control position only; aircraft effect unverified",
            )
            return True
        return False

    if read_dcsbios is _DEFAULT_READ_DCSBIOS:
        get_mirror().observe_stream(session, catalog.aircraft, seconds, observe, stop)
    else:
        read_dcsbios(seconds, "tcp", observe)
    if sent_at is None and not result["confirmed"]:
        raise InvalidInputError("No fresh matching aircraft/control observation; no command sent.")


def _release(
    dcs_dir: Path, aircraft: str, session: str, identifier: str, result: dict[str, JsonValue]
) -> None:
    result["release_status"] = "unavailable: original aircraft/session not established"
    identity = bridge_status(dcs_dir)
    if identity.get("session") == session and identity.get("aircraft") == aircraft:
        result["release_status"] = "release attempted; transport outcome unconfirmed"
        _send(identifier, "0")
        result["release_sent"] = True
        result["release_status"] = "release sent; physical release unverified"
    else:
        result["verification"] = (
            "release unavailable: aircraft/session changed; outcome unconfirmed"
        )


def execute(  # noqa: PLR0913, PLR0917 - explicit authorization and protocol arguments
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    interface: str,
    argument: str | int,
    allow_commands: bool,
    stop: threading.Event | None = None,
    *,
    expected_session: str | None = None,
    seconds: float = 3,
) -> dict[str, JsonValue]:
    if allow_commands is not True:
        raise InvalidInputError("Enable explicit command execution before sending cockpit inputs.")
    if not math.isfinite(seconds) or not 0 < seconds <= 10:
        raise InvalidInputError("Observation duration must be in (0, 10] seconds.")
    cancelled = stop or threading.Event()
    catalog = _load(dcs_dir, aircraft)
    control = catalog.control(identifier)
    if control is None or not control.inputs:
        raise InvalidInputError("No advertised input control with that identifier.")
    wire, pulse, spec = _command(control, interface, argument)
    output = _output(control, spec, pulse)
    with _action_lock(dcs_dir, wait_s=1.8):
        session = expected_session or live_session(dcs_dir, aircraft)
        _session(dcs_dir, aircraft, session, cancelled)
        result: dict[str, JsonValue] = {
            "aircraft": aircraft,
            "identifier": identifier,
            "interface": interface,
            "argument": wire,
            "session": session,
            "provider": "dcs-bios",
            "seat": _seat(control),
            "sent": False,
            "confirmed": False,
            "observed": None,
            "before": None,
            "release_sent": False,
            "release_status": "not required",
            "verification": "sent/unconfirmed; no aircraft effect inferred",
            "retry": "none",
        }
        try:
            if output:
                _verified_send(
                    dcs_dir, catalog, control, output, wire, session, cancelled, seconds, result
                )
            else:
                _session(dcs_dir, aircraft, session, cancelled)
                try:
                    _send(identifier, wire)
                    result["sent"] = True
                    if pulse:
                        cancelled.wait(0.15)
                finally:
                    if pulse:
                        _release(dcs_dir, aircraft, session, identifier, result)
            if live_session(dcs_dir, aircraft) != session or cancelled.is_set():
                result.update(
                    confirmed=False,
                    observed=None,
                    verification="session changed/cancelled; outcome unconfirmed",
                )
        except (OSError, InvalidInputError, InterruptedError) as exc:
            if not result["sent"]:
                raise
            result.update(
                confirmed=False, observed=None, verification=f"outcome unconfirmed: {exc}"
            )
        return result
