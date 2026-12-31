# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolved FC3 bindings and installed Heatblur proxy commands; never arbitrary Lua."""

import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from dcsctl.adapters.actions import _action_lock, live_session
from dcsctl.adapters.dcs_runtime import bridge_status, find_install, send_request
from dcsctl.core.aircraft_modules import F14, FC3, SUPPORTED
from dcsctl.core.errors import InvalidInputError

__all__ = ["F14", "FC3", "SUPPORTED"]


@dataclass(frozen=True)
class Binding:
    identifier: str
    description: str
    category: str
    unavailable: str = ""
    combos: str = ""


def catalogue(dcs_dir: Path, aircraft: str, *, refresh: bool = False) -> list[Binding]:
    if aircraft not in SUPPORTED:
        raise InvalidInputError(
            "Native catalogue requires FC3, P-51D/TF-51D, F-14, FA-18C, F-16C, A-4E-C or F-22A."
        )
    path = dcs_dir / "dcsctl" / f"catalog-{aircraft}.tsv"
    session = bridge_status(dcs_dir).get("session", "")
    if refresh or not path.exists():
        with _action_lock(dcs_dir, wait_s=1.8):
            sequence = send_request(dcs_dir, f"catalog {aircraft}", expected_session=session)
            _wait(dcs_dir, session, sequence, f"catalog {aircraft} ready", threading.Event())
    data = path.read_text(encoding="utf-8")
    if len(data) > 2_000_000:
        raise InvalidInputError("Native catalogue exceeds size limit.")
    lines = data.splitlines()
    if not lines or lines[0] != f"1\t{session}\t{aircraft}":
        if not refresh:
            return catalogue(dcs_dir, aircraft, refresh=True)
        raise InvalidInputError("Native catalogue session mismatch.")
    result = []
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) not in (4, 5) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", fields[0]):
            raise InvalidInputError("Malformed native catalogue row.")
        result.append(Binding(*fields))
    if not result:
        raise InvalidInputError("Native catalogue is empty.")
    return result


def _wait(dcs_dir: Path, session: str, sequence: int, prefix: str, stop: threading.Event) -> str:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if stop.wait(0.1):
            return "Cancelled after sending; outcome unverified. No automatic retry."
        state = bridge_status(dcs_dir)
        if not state:
            continue
        if state.get("session") != session:
            raise InvalidInputError("Session changed; outcome unverified. No automatic retry.")
        if state.get("request_seq") != str(sequence):
            continue
        last = state.get("last", "")
        if last.startswith(prefix):
            return last
        if "pending release" not in last:
            raise InvalidInputError(f"Hook did not accept command: {last}")
    raise InvalidInputError("Hook acknowledgement timed out; no automatic retry.")


def execute(  # noqa: PLR0913 - explicit session and authorization boundary
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set():
        raise InvalidInputError("Native commands are disabled or cancelled.")
    binding = next((b for b in catalogue(dcs_dir, aircraft) if b.identifier == identifier), None)
    if binding is None or binding.unavailable or identifier.startswith("axis_"):
        raise InvalidInputError(binding.unavailable if binding else "Unknown native binding.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if live_session(dcs_dir, aircraft) != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before command.")
        sequence = send_request(dcs_dir, f"bind {identifier}", expected_session=expected_session)
        acknowledgement = _wait(
            dcs_dir, expected_session, sequence, f"bind {identifier} sent", stop
        )
    if acknowledgement.startswith("Cancelled"):
        return acknowledgement
    status = "sent and released" if acknowledgement.endswith("sent and released") else "sent"
    return f"{binding.description}: {status}. Aircraft effect unverified; no retry."


def execute_axis(  # noqa: PLR0913, PLR0917 - explicit authorization and session boundary
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    value: float,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set() or not math.isfinite(value) or not -1 <= value <= 1:
        raise InvalidInputError("Axis commands need opt-in and a finite value between -1 and 1.")
    binding = next((b for b in catalogue(dcs_dir, aircraft) if b.identifier == identifier), None)
    if binding is None or binding.unavailable or not identifier.startswith("axis_"):
        raise InvalidInputError("Unknown or unavailable axis.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if live_session(dcs_dir, aircraft) != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before axis command.")
        wire = f"axis {identifier}_{value:.6f}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        acknowledgement = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if acknowledgement.startswith("Cancelled"):
        return acknowledgement
    return (
        f"{binding.description}: sent value {value:g}; effect unverified. "
        "No automatic return to neutral; another input must change it."
    )


def jester_catalogue(aircraft: str, install: Path | None = None) -> list[Binding]:
    if aircraft not in F14:
        raise InvalidInputError("Jester requires an F-14 variant.")
    root = install or Path(find_install().path)
    source = (root / "Mods/aircraft/F14/Cockpit/command_defs.lua").read_text(encoding="utf-8")
    result = []
    for name, number in re.findall(r"\b(PROXY_[A-Za-z0-9_]+)\s*=\s*(100[0-9]{2})\s*,", source):
        n = int(number)
        if n in (10023, 10099) or not (10000 <= n <= 10047 or 10080 <= n <= 10088):
            continue
        if 10036 <= n <= 10047 and aircraft != "F-14BU":
            continue
        result.append(
            Binding(number, name.removeprefix("PROXY_").replace("_", " "), "Jester/Iceman")
        )
    return result


def execute_jester(  # noqa: PLR0913, PLR0917 - explicit session and authorization boundary
    dcs_dir: Path,
    aircraft: str,
    identifier: str,
    value: float,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set() or not math.isfinite(value) or not -1 <= value <= 1:
        raise InvalidInputError("Jester needs opt-in and a finite value between -1 and 1.")
    binding = next((b for b in jester_catalogue(aircraft) if b.identifier == identifier), None)
    if binding is None:
        raise InvalidInputError("Jester command is not in the installed catalogue.")
    # The only indefinite proxy action is BU IR lasing; require its bounded duration form.
    if identifier == "10047" and value < 0:
        raise InvalidInputError("Use a bounded lasing duration (0 to 1), not indefinite lasing.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if live_session(dcs_dir, aircraft) != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before command.")
        wire = f"jester {identifier}_{value:.6f}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        acknowledgement = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if acknowledgement.startswith("Cancelled"):
        return acknowledgement
    return f"{binding.description}: sent. Jester response and aircraft effect unverified; no retry."


def execute_view(  # noqa: PLR0913 - explicit session and authorization boundary
    dcs_dir: Path,
    command_id: int,
    label: str,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set():
        raise InvalidInputError("View commands are disabled or cancelled.")
    with _action_lock(dcs_dir, wait_s=1.8):
        if bridge_status(dcs_dir).get("session") != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before view command.")
        wire = f"view {command_id}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        ack = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if ack.startswith("Cancelled"):
        return ack
    return f"{label}: sent."


def execute_radio_menu(
    dcs_dir: Path,
    command_ids: tuple[int, ...],
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    if not allow or stop.is_set() or not command_ids:
        raise InvalidInputError("Radio commands require opt-in and at least one menu step.")
    payload = ",".join(str(cid) for cid in command_ids)
    with _action_lock(dcs_dir, wait_s=1.8):
        if bridge_status(dcs_dir).get("session") != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before radio command.")
        wire = f"radio {payload}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        ack = _wait(dcs_dir, expected_session, sequence, wire + " sent", stop)
    if ack.startswith("Cancelled"):
        return ack
    return f"Radio menu sequence ({len(command_ids)} steps): sent."


def execute_tune_radio(  # noqa: PLR0913, PLR0917 - explicit radio device & safety boundary
    dcs_dir: Path,
    dev_id: int,
    freq_mhz: float,
    modulation: str,
    allow: bool,
    stop: threading.Event,
    *,
    expected_session: str,
) -> str:
    """Programmatically tune a DCS cockpit radio transceiver via dcsctl-hook.lua."""
    if not allow or stop.is_set():
        raise InvalidInputError("Radio tune commands are disabled or cancelled.")
    if not (1 <= dev_id <= 120) or not (1.0 <= freq_mhz <= 1500.0):
        raise InvalidInputError(f"Radio tune out of range: dev={dev_id}, freq={freq_mhz} MHz.")
    mod_code = 1 if modulation.strip().upper() == "FM" else 0
    freq_hz = round(freq_mhz * 1_000_000)
    with _action_lock(dcs_dir, wait_s=1.8):
        if bridge_status(dcs_dir).get("session") != expected_session or stop.is_set():
            raise InvalidInputError("Session changed or request cancelled before radio tune.")
        wire = f"tune {dev_id},{freq_hz},{mod_code}"
        sequence = send_request(dcs_dir, wire, expected_session=expected_session)
        ack = _wait(dcs_dir, expected_session, sequence, f"tune {dev_id} ", stop)
    if ack.startswith("Cancelled"):
        return ack
    return f"Tuned radio dev {dev_id} to {freq_mhz:.3f} MHz {'FM' if mod_code else 'AM'} ({ack})."
