# SPDX-License-Identifier: GPL-3.0-or-later
"""One catalogue/observation/execution boundary shared by chat and MCP."""

import hashlib
import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Literal

from dcsctl.adapters import bios, catalog_tools
from dcsctl.adapters.actions import set_gear
from dcsctl.adapters.dcs_runtime import bridge_status, status_mtime_ns
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


def identity(profile: Path) -> dict[str, str]:
    state = bridge_status(profile)
    if time.time() - status_mtime_ns(profile) / 1e9 > 3:
        raise InvalidInputError("Simulator status is stale. Start DCS or wait for the bridge.")
    if not state.get("aircraft") or not state.get("session"):
        raise InvalidInputError("Enter a cockpit before browsing aircraft commands or telemetry.")
    return state


def command_id(tool: catalog_tools.Tool) -> str:
    key = (tool.source, tool.identifier, tool.interface, tool.label, tool.fixed, tool.value_schema)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:20]


def gear_state(tool: catalog_tools.Tool) -> Literal["up", "down"] | None:
    # Transport exceptions for the existing verified FC3 executor, not language aliases.
    if tool.source == "native" and tool.unavailable == "use gear up or gear down":
        if tool.identifier.startswith("d430p"):
            return "up"
        if tool.identifier.startswith("d431p"):
            return "down"
    return None


def commands(profile: Path, aircraft: str) -> tuple[catalog_tools.Tool, ...]:
    return catalog_tools.inventory(profile, aircraft)


def words(text: str) -> list[str]:
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") else w
        for w in re.findall(r"[a-z0-9]+", text.lower())
    ]


def matches(label: str, query: str) -> bool:
    return all(any(word.startswith(part) for word in words(label)) for part in words(query))


def describe(tool: catalog_tools.Tool) -> dict[str, Any]:
    return {
        "id": command_id(tool),
        "label": tool.label,
        "category": tool.category,
        "source": tool.source,
        "interface": tool.interface,
        "arguments": tool.schema()["parameters"],
        "unavailable": "" if gear_state(tool) else tool.unavailable,
    }


def list_commands(profile: Path, query: str = "", offset: int = 0) -> dict[str, Any]:
    if not 0 <= offset <= 20000:
        raise InvalidInputError("Invalid catalogue offset.")
    state = identity(profile)
    selected = [
        t
        for t in commands(profile, state["aircraft"])
        if matches(t.label + " " + t.category, query)
    ]
    return {
        "aircraft": state["aircraft"],
        "session": state["session"],
        "total": len(selected),
        "offset": offset,
        "commands": [describe(t) for t in selected[offset : offset + 30]],
    }


def execute(  # noqa: PLR0913, PLR0917 - explicit command and original session
    settings: ChatSettings,
    identifier: str,
    value: Any,
    aircraft: str,
    session: str,
    stop: threading.Event,
) -> str:
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if not settings.commands_enabled:
        raise InvalidInputError("Enable cockpit commands in Settings first.")
    profile = Path(settings.dcs_dir)
    state = identity(profile)
    if (state["aircraft"], state["session"]) != (aircraft, session):
        raise InvalidInputError("Aircraft/session changed. Start the command again.")
    found = [t for t in commands(profile, aircraft) if command_id(t) == identifier]
    if len(found) != 1:
        raise InvalidInputError("Command changed or is no longer installed. Browse again.")
    tool = found[0]
    gear = gear_state(tool)
    if gear:
        if value is not None or not settings.gear_enabled:
            raise InvalidInputError("Gear arguments or execution permission are invalid.")
        result = set_gear(profile, gear, True, stop, expected_session=session, aircraft=aircraft)
        return f"Gear {gear}: {result['reason']}; confirmed={result['confirmed']}."
    action = tool.proposal({"value": value} if tool.value_schema else {})
    if not tool.value_schema and value is not None:
        raise InvalidInputError("This command takes no value.")
    return catalog_tools.execute(profile, aircraft, action, stop, session)


def telemetry_fields(profile: Path, query: str = "", offset: int = 0) -> dict[str, Any]:
    if not 0 <= offset <= 20000:
        raise InvalidInputError("Invalid telemetry offset.")
    state = identity(profile)
    catalog = bios.load_catalog(bios.definitions(profile), state["aircraft"])
    found = [
        c
        for c in catalog.controls
        if c.outputs and matches(c.identifier + " " + c.description + " " + c.category, query)
    ]
    return {
        "aircraft": state["aircraft"],
        "session": state["session"],
        "total": len(found),
        "fields": [
            {
                "id": c.identifier,
                "description": c.description,
                "outputs": [o.model_dump(mode="json") for o in c.outputs],
            }
            for c in found[offset : offset + 30]
        ],
    }


def observe(profile: Path, identifiers: list[str]) -> dict[str, Any]:
    if not 1 <= len(identifiers) <= 30:
        raise InvalidInputError("Read between 1 and 30 telemetry fields at a time.")
    state = identity(profile)
    snapshot = bios.snapshot(
        profile, state["aircraft"], identifiers, seconds=2, transport="tcp", wait_for_fields=True
    )
    return {**snapshot, "simulator_status": state}
