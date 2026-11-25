# SPDX-License-Identifier: GPL-3.0-or-later
"""A bounded, simultaneous axis vector followed by pause; no flight policy."""

import threading
import time
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_runtime, dcs_tools, flight_observation
from dcsctl.adapters.actions import _action_lock
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.mission import FlightStep


def execute(settings: ChatSettings, args: FlightStep, stop: threading.Event) -> dict[str, Any]:
    if not settings.commands_enabled or stop.is_set():
        raise InvalidInputError("Flight stepping is disabled or cancelled.")
    profile = Path(settings.dcs_dir)
    catalog = {dcs_tools.command_id(t): t for t in dcs_tools.commands(profile, args.aircraft)}
    values = []
    seen: set[str] = set()
    for axis in args.axes:
        tool = catalog.get(axis.command_id)
        if not tool or tool.source != "axis" or tool.unavailable or axis.command_id in seen:
            raise InvalidInputError("Flight step needs distinct, available catalogue axes.")
        tool.proposal({"value": axis.value})
        values.append(f"{tool.identifier}:{axis.value:.6f}")
        seen.add(axis.command_id)
    with _action_lock(profile):
        state = dcs_tools.identity(profile)
        if (state["aircraft"], state["session"]) != (args.aircraft, args.session):
            raise InvalidInputError("Aircraft/session changed before flight step.")
        if state.get("multiplayer") != "false" or stop.is_set():
            raise InvalidInputError(
                "Flight stepping requires an uncancelled single-player session."
            )
        sequence = dcs_runtime.send_request(
            profile, f"step {args.seconds:.3f}_" + ",".join(values), expected_session=args.session
        )
        deadline = time.monotonic() + args.seconds + 15
        while time.monotonic() < deadline:
            if stop.wait(0.1):
                dcs_runtime.send_request(profile, "pause", expected_session=args.session)
                raise InterruptedError(
                    "Flight step cancelled; pause requested, outcome unverified."
                )
            state = dcs_tools.identity(profile)
            if state["session"] != args.session:
                raise InvalidInputError("Flight step session changed; no retry.")
            if state.get("request_seq") != str(sequence):
                continue
            if state.get("last") == "step completed" and state.get("paused") == "true":
                return {
                    "mode": "stepped_simulation",
                    "observation": flight_observation.snapshot(profile),
                }
            if state.get("last") != "step accepted":
                raise InvalidInputError("Flight step rejected: " + state.get("last", "unknown"))
        dcs_runtime.send_request(profile, "pause", expected_session=args.session)
        raise InvalidInputError("Flight step timed out; pause requested, no retry.")
