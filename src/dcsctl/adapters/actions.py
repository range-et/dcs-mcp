# SPDX-License-Identifier: GPL-3.0-or-later
"""Small non-momentary lighting action catalogue; no held inputs or blind retries."""

import importlib
import math
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from dcsctl.adapters import bios
from dcsctl.adapters.dcs_runtime import bridge_status, read_dcsbios, send_request
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError, IoError

LIGHTS = {
    "F-15C": ("EXT_POSITION_LIGHT_LEFT", 1),
    "P-51D": ("COCKPIT_LIGHTS", 65535),
    "P-51D-30-NA": ("COCKPIT_LIGHTS", 65535),
    "F-14B": ("PLT_LIGHT_INTENT_CONSOLE", 8),
    "F-14A-135-GR": ("PLT_LIGHT_INTENT_CONSOLE", 8),
}


def _gear_snapshot(
    dcs_dir: Path, session: str, aircraft: str = "F-15C"
) -> tuple[dict[str, str], float, int]:
    if live_session(dcs_dir, aircraft) != session:
        raise InvalidInputError("Gear action session changed.")
    state = bridge_status(dcs_dir)
    if (
        state.get("session") != session
        or state.get("gear_capability") != f"{aircraft}-v1"
        or state.get("aircraft") != aircraft
        or state.get("paused") != "false"
        or state.get("multiplayer") != "false"
        or state.get("protocol") != "1"
    ):
        raise InvalidInputError("Fresh F-15C gear capability is unavailable.")
    try:
        position = float(state["gear_position"])
    except (KeyError, ValueError):
        raise InvalidInputError("Gear position is unavailable.") from None
    if not math.isfinite(position) or not 0 <= position <= 1:
        raise InvalidInputError("Gear position is invalid.")
    return state, position, (dcs_dir / "dcsctl/status.txt").stat().st_mtime_ns


def _gear_envelope(state: dict[str, str], requested: str) -> None:
    try:
        speed = float(state["gear_ias_mps"])
        height = float(state["gear_agl_m"])
    except (KeyError, ValueError):
        raise InvalidInputError(
            "Fresh gear airspeed and height observations are required."
        ) from None
    if not math.isfinite(speed) or not math.isfinite(height) or speed < 0:
        raise InvalidInputError("Gear airspeed or height observation is invalid.")
    if requested == "down" and speed > 128.6:
        raise InvalidInputError("Gear extension refused above 128.6 m/s indicated airspeed.")
    if requested == "up" and height < 5:
        raise InvalidInputError("Gear retraction refused below 5 m above ground.")


def _gear_session(dcs_dir: Path, expected: str | None, stop: threading.Event, aircraft: str) -> str:
    if stop.is_set():
        raise InterruptedError("Gear request cancelled before sending.")
    session = live_session(dcs_dir, aircraft)
    if expected is not None and session != expected:
        raise InvalidInputError("Session changed during recognition; no gear action sent.")
    return session


def set_gear(  # noqa: PLR0913 - explicit authorization, cancellation and session boundary
    dcs_dir: Path,
    requested: Literal["up", "down"],
    allow_live: bool,
    stop: threading.Event | None = None,
    *,
    timeout: float = 20,
    expected_session: str | None = None,
    aircraft: str = "F-15C",
) -> dict[str, JsonValue]:
    """One explicit command; success requires fresh, correlated simulator confirmation."""
    if not allow_live or requested not in ("up", "down"):
        raise InvalidInputError("Gear commands require explicit live opt-in and up/down state.")
    if not math.isfinite(timeout) or not 0 < timeout <= 20:
        raise InvalidInputError("Gear confirmation timeout must be in (0, 20] seconds.")
    cancelled = stop or threading.Event()
    with _action_lock(dcs_dir):
        session = _gear_session(dcs_dir, expected_session, cancelled, aircraft)
        state, before, stamp = _gear_snapshot(dcs_dir, session, aircraft)
        target = 0 if requested == "up" else 1
        result: dict[str, JsonValue] = {
            "aircraft": aircraft,
            "action": "gear",
            "requested": requested,
            "before": before,
            "observed": before,
            "sent": False,
            "confirmed": False,
            "session": session,
            "provider": "supplementary-lua",
            "retry": "none; ambiguous outcomes are never retried automatically",
        }
        if abs(before - target) <= 0.01:
            return {**result, "confirmed": True, "reason": "already in requested position"}
        _gear_envelope(state, requested)
        if cancelled.is_set():
            raise InterruptedError("Gear request cancelled before sending.")
        sequence = send_request(dcs_dir, f"gear {requested}", expected_session=session)
        result.update(sent=True, request_seq=sequence, observed=None)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cancelled.wait(0.2):
                return {**result, "reason": "cancelled after sending; outcome unconfirmed"}
            try:
                current, position, current_stamp = _gear_snapshot(dcs_dir, session, aircraft)
            except (InvalidInputError, OSError) as exc:
                return {**result, "reason": f"outcome unconfirmed: {exc}"}
            if current_stamp <= stamp:
                continue
            if current.get("request_seq") != str(sequence):
                continue
            acknowledgement = current.get("last", "")
            if acknowledgement != f"gear {requested} accepted":
                return {**result, "reason": f"hook refused or ambiguous: {acknowledgement}"}
            result["observed"] = position
            if abs(position - target) <= 0.01:
                return {**result, "confirmed": True, "reason": "verified gear position"}
        return {**result, "reason": "confirmation timed out; outcome unconfirmed"}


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


@contextmanager
def _action_lock(dcs_dir: Path) -> Iterator[None]:
    folder = dcs_dir / "dcsctl"
    if folder.resolve() != dcs_dir.resolve() / "dcsctl":
        raise InvalidInputError("Linked action directories are refused.")
    folder.mkdir(exist_ok=True)
    path = folder / "action.lock"
    if path.is_symlink() or path.is_junction():
        raise InvalidInputError("Linked action locks are refused.")
    with path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        module = importlib.import_module("msvcrt" if sys.platform == "win32" else "fcntl")
        try:
            if sys.platform == "win32":
                module.locking(handle.fileno(), module.LK_NBLCK, 1)
            else:
                module.flock(handle.fileno(), module.LOCK_EX | module.LOCK_NB)
        except OSError as exc:
            raise IoError("Another cockpit action is active; no action sent.") from exc
        yield  # Closing releases the OS lock, including on exceptions or process exit.


def set_light(dcs_dir: Path, aircraft: str, value: int, allow_live: bool) -> dict[str, JsonValue]:
    with _action_lock(dcs_dir):
        return _set_light(dcs_dir, aircraft, value, allow_live)


def _set_light(dcs_dir: Path, aircraft: str, value: int, allow_live: bool) -> dict[str, JsonValue]:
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
