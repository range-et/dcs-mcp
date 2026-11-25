# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogue-derived command prompts, scoped to a chat and aircraft session."""

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_tools, mission_tools
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.errors import InvalidInputError


@dataclass
class Prompt:
    aircraft: str
    session: str
    tools: tuple[Tool, ...]
    expires: float
    value: bool = False


_pending: dict[tuple[str, str], Prompt] = {}
_lock = threading.Lock()


def _remember(key: tuple[str, str], prompt: Prompt) -> None:
    with _lock:
        for old in [k for k, p in _pending.items() if p.expires < time.monotonic()]:
            del _pending[old]
        if len(_pending) >= 100:
            del _pending[next(iter(_pending))]
        _pending[key] = prompt


def _menu(prompt: Prompt) -> str:
    rows = []
    for index, tool in enumerate(prompt.tools, 1):
        reason = dcs_tools.describe(tool)["unavailable"]
        suffix = f" [unavailable: {reason}]" if reason else ""
        rows.append(f"{index}. {tool.label} ({tool.interface}){suffix}")
    return (
        f"{prompt.aircraft} — choose a number or option:\n"
        + "\n".join(rows)
        + ("\n/cancel to cancel. Refine with /<control words> if more choices are needed.")
    )


def _choose(tools: tuple[Tool, ...], text: str) -> tuple[Tool, ...]:
    if text.isdigit() and 1 <= int(text) <= len(tools):
        return (tools[int(text) - 1],)
    exact = tuple(t for t in tools if text.lower() in (t.label.lower(), dcs_tools.command_id(t)))
    if exact:
        return exact
    # Options are derived from catalogue labels; no dictionary of user phrases.
    suffix = (
        tuple(
            t
            for t in tools
            if dcs_tools.words(t.label)[-len(dcs_tools.words(text)) :] == dcs_tools.words(text)
        )
        if dcs_tools.words(text)
        else ()
    )
    available = tuple(t for t in suffix if not dcs_tools.describe(t)["unavailable"])
    return available or suffix


def _value(text: str, tool: Tool) -> Any:
    schema = json.loads(tool.value_schema)
    if schema["type"] == "string":
        return text
    try:
        return json.loads(text)
    except ValueError as exc:
        raise InvalidInputError("Enter a value in the displayed range, or /cancel.") from exc


def _finish(  # noqa: PLR0913, PLR0917 - explicit prompt, selection and cancellation
    store: ChatStore,
    key: tuple[str, str],
    prompt: Prompt,
    tool: Tool,
    value_text: str | None,
    stop: threading.Event,
) -> str:
    reason = dcs_tools.describe(tool)["unavailable"]
    if reason:
        return f"{tool.label}: unavailable — {reason}."
    if tool.value_schema and value_text is None:
        prompt.tools, prompt.value = (tool,), True
        _remember(key, prompt)
        return f"{tool.label} — enter value: {tool.value_schema}\n/cancel to cancel."
    value = _value(value_text, tool) if value_text is not None and tool.value_schema else None
    # Consume before dispatch: failures/uncertain sends are never replayed by a later answer.
    with _lock:
        _pending.pop(key, None)
    return dcs_tools.execute(
        store.settings(), dcs_tools.command_id(tool), value, prompt.aircraft, prompt.session, stop
    )


def reply(  # noqa: PLR0911, PLR0912, PLR0915 - prompt workflow branches
    store: ChatStore, chat: str, text: str, stop: threading.Event
) -> str | None:
    key = (str(store.path.resolve()), chat)
    text = text.strip()
    with _lock:
        pending = _pending.get(key)
    if not text.startswith("/") and pending is None:
        return None
    if stop.is_set():
        raise InterruptedError("Command cancelled.")
    if text.lower() == "/cancel":
        with _lock:
            _pending.pop(key, None)
        return "Cancelled."
    settings = store.settings()
    if not settings.dcs_dir:
        return "Configure the DCS profile in Settings."
    profile = Path(settings.dcs_dir)
    if text.startswith("/mission ") or text == "/flight":
        with _lock:
            _pending.pop(key, None)
        command, _, argument = text.removeprefix("/mission ").partition(" ")
        if command == "step":
            return json.dumps(
                mission_tools.MissionTools(store, stop).call("flight_step", json.loads(argument)),
                indent=2,
            )
        mission_actions: dict[str, tuple[str, dict[str, Any]]] = {
            "/flight": ("flight_observe", {}),
            "start": ("mission_start", {"mission": argument}),
            "briefing": ("mission_briefing", {"mission": argument}),
            "stop": ("mission_stop", {}),
            "pause": ("mission_pause", {"paused": True}),
            "resume": ("mission_pause", {"paused": False}),
        }
        name, arguments = mission_actions.get(command, ("", {}))
        if not name:
            return "/mission start|briefing <path>, stop, pause, resume, step <JSON>; /flight"
        return json.dumps(mission_tools.MissionTools(store, stop).call(name, arguments), indent=2)
    state = dcs_tools.identity(profile)
    if not text.startswith("/") and pending is not None:
        if pending.expires < time.monotonic() or (pending.aircraft, pending.session) != (
            state["aircraft"],
            state["session"],
        ):
            with _lock:
                _pending.pop(key, None)
            return "Command expired or aircraft changed. Start the slash command again."
        if pending.value:
            return _finish(store, key, pending, pending.tools[0], text, stop)
        selected = _choose(pending.tools, text)
        if len(selected) == 1:
            return _finish(store, key, pending, selected[0], None, stop)
        return _menu(pending)
    with _lock:
        _pending.pop(key, None)
    query = text[1:].strip()
    head, _, tail = query.partition(" ")
    if head == "status":
        return json.dumps(state, ensure_ascii=False, indent=2)
    if head == "telemetry":
        return json.dumps(dcs_tools.telemetry_fields(profile, tail), ensure_ascii=False, indent=2)
    if head == "read":
        return json.dumps(dcs_tools.observe(profile, tail.split()), ensure_ascii=False, indent=2)
    if head in ("commands", "help"):
        query = tail
    tools = dcs_tools.commands(profile, state["aircraft"])
    exact_id = [t for t in tools if dcs_tools.command_id(t) == head]
    prompt = Prompt(state["aircraft"], state["session"], (), time.monotonic() + 120)
    if exact_id:
        if tail and not exact_id[0].value_schema:
            return "This command takes no value."
        return _finish(store, key, prompt, exact_id[0], tail or None, stop)
    selected = tuple(t for t in tools if dcs_tools.matches(t.label, query))
    exact = _choose(tools, query)
    if exact:
        selected = exact
    # Never execute an empty query or a category match. One explicit label match is required.
    if head not in ("commands", "help") and query and len(selected) == 1:
        return _finish(store, key, prompt, selected[0], None, stop)
    if not selected:
        return "No matching installed control. Use /commands or /<control words>."
    prompt.tools = selected[:30]
    _remember(key, prompt)
    return _menu(prompt)
