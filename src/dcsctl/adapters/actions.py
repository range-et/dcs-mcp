# SPDX-License-Identifier: GPL-3.0-or-later
"""Small non-momentary lighting action catalogue; no held inputs or blind retries."""

import socket
import time
from pathlib import Path

from pydantic import JsonValue

from dcsctl.adapters import bios
from dcsctl.adapters.dcs_runtime import bridge_status, read_dcsbios, send_request
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError

LIGHTS = {
    "F-15C": ("EXT_POSITION_LIGHT_LEFT", 1),
    "P-51D": ("COCKPIT_LIGHTS", 65535),
    "P-51D-30-NA": ("COCKPIT_LIGHTS", 65535),
    "F-14B": ("PLT_LIGHT_INTENT_CONSOLE", 8),
    "F-14A-135-GR": ("PLT_LIGHT_INTENT_CONSOLE", 8),
}


def live_session(dcs_dir: Path, aircraft: str) -> str:
    state = bridge_status(dcs_dir)
    if (
        state.get("protocol") != "1"
        or state.get("multiplayer") != "false"
        or state.get("paused") != "false"
        or state.get("aircraft") != aircraft
        or not state.get("session")
    ):
        raise InvalidInputError(
            "Action requires a matching live, unpaused single-player hook session."
        )
    if time.time() - (dcs_dir / "dcsctl" / "status.txt").stat().st_mtime > 3:
        raise InvalidInputError("Action refused: stale hook status.")
    return state["session"]


def set_light(dcs_dir: Path, aircraft: str, value: int, allow_live: bool) -> dict[str, JsonValue]:
    if not allow_live or aircraft not in LIGHTS:
        raise InvalidInputError(
            "Use --allow-live and a supported aircraft for this lighting action."
        )
    identifier, maximum = LIGHTS[aircraft]
    if type(value) is not int or not 0 <= value <= maximum:
        raise InvalidInputError(f"Lighting value must be an integer between 0 and {maximum}.")
    session = live_session(dcs_dir, aircraft)
    catalog = bios.load_catalog(bios.definitions(dcs_dir), aircraft)
    control = catalog.control(identifier)
    if control is None:
        raise InvalidInputError("Installed DCS-BIOS lacks the lighting observation.")
    if aircraft != "F-15C" and not any(
        i.interface == "set_state" and i.max_value == maximum for i in control.inputs
    ):
        raise InvalidInputError("Installed DCS-BIOS lighting input does not match the allowlist.")
    name_control = catalog.control("_ACFT_NAME")
    if not control.outputs or name_control is None or not name_control.outputs:
        raise InvalidInputError("Installed DCS-BIOS lacks aircraft/control observations.")
    output, name_output = control.outputs[0], name_control.outputs[0]
    old: int | None = None
    observed: int | None = None
    sent_at: float | None = None
    confirmed = False

    def observe(memory: ExportMemory) -> bool:
        nonlocal old, observed, sent_at, confirmed
        current = output.read(memory)
        updated = memory.oldest_update(output.address, 2)
        if (
            name_output.read(memory) != aircraft
            or type(current) is not int
            or updated is None
            or time.monotonic() - updated > 1
        ):
            return False
        observed = current
        if old is None:
            if live_session(dcs_dir, aircraft) != session:
                raise InvalidInputError("Session changed before action; no action sent.")
            old = current
            if old == value:
                confirmed = True  # fresh state already satisfies the request
                return True
            # Keep this subscription open across the send. Opening a new connection
            # afterwards can miss the delta and wait indefinitely for an autosync.
            sent_at = time.monotonic()
            if aircraft == "F-15C":
                send_request(dcs_dir, "navlights")
            else:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.sendto(f"{identifier} {value}\n".encode("ascii"), ("127.0.0.1", 7778))
        elif sent_at is not None and updated > sent_at and current == value:
            confirmed = True
            return True
        return False

    _, frames = read_dcsbios(60, "tcp", observe)
    if old is None:
        raise InvalidInputError("No fresh lighting observation; no action sent.")
    same_session = live_session(dcs_dir, aircraft) == session
    return {
        "aircraft": aircraft,
        "action": "lights",
        "requested": value,
        "before": old,
        "observed": observed if confirmed and same_session else None,
        "confirmed": same_session and confirmed,
        "frames": frames,
        "sent": sent_at is not None,
        "session": session,
        "provider": "supplementary-lua" if aircraft == "F-15C" else "dcs-bios",
        "retry": "none; ambiguous outcomes are never retried automatically",
    }
