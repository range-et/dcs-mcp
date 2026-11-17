# SPDX-License-Identifier: GPL-3.0-or-later
"""Small non-momentary lighting action catalogue; no held inputs or blind retries."""

import socket
import time
from pathlib import Path

from pydantic import JsonValue

from dcsctl.adapters import bios
from dcsctl.adapters.dcs_runtime import bridge_status, send_request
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


def _field(snapshot: dict[str, JsonValue], identifier: str) -> int | None:
    fields = snapshot.get("fields")
    if isinstance(fields, dict) and isinstance((entry := fields.get(identifier)), dict):
        value = entry.get("value")
        if entry.get("state") == "fresh" and isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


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
    before = bios.snapshot(
        dcs_dir, aircraft, [identifier], seconds=60, transport="tcp", wait_for_fields=True
    )
    old = _field(before, identifier)
    if before.get("state") == "session_mismatch" or old is None:
        raise InvalidInputError("No fresh lighting observation; no action sent.")
    if live_session(dcs_dir, aircraft) != session:
        raise InvalidInputError("Session changed before action; no action sent.")
    if old != value:
        if aircraft == "F-15C":
            send_request(dcs_dir, "navlights")  # one toggle only, based on fresh observation
        else:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(f"{identifier} {value}\n".encode("ascii"), ("127.0.0.1", 7778))
    after = bios.snapshot(
        dcs_dir,
        aircraft,
        [identifier],
        seconds=60,
        transport="tcp",
        wait_for_fields=True,
        expected_values={identifier: value},
    )
    observed = _field(after, identifier)
    same_session = live_session(dcs_dir, aircraft) == session
    return {
        "aircraft": aircraft,
        "action": "lights",
        "requested": value,
        "before": old,
        "observed": observed,
        "confirmed": same_session and observed == value,
        "sent": old != value,
        "session": session,
        "provider": "supplementary-lua" if aircraft == "F-15C" else "dcs-bios",
        "retry": "none; ambiguous outcomes are never retried automatically",
    }
