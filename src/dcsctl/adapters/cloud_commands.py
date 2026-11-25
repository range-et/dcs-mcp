# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenRouter interpretation produces proposals, never executable code or command IDs."""

import json
import threading
import urllib.error
import urllib.request
from typing import Any, override

from dcsctl.adapters.needle_commands import DESCRIPTIONS, MODELS, Intent


class NoRedirect(urllib.request.HTTPRedirectHandler):
    @override
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def interpret(
    aircraft: str, text: str, model: str, api_key: str, stop: threading.Event
) -> Intent | str | None:
    if stop.is_set():
        raise InterruptedError("Command cancelled before cloud interpretation.")
    if not api_key.strip():
        return None
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": f"You are Joker 2, a DCS simulator copilot for {aircraft}. "
                "Interpret only explicit, unconditional requests for one aircraft action. "
                "Use the supplied tools to propose a semantic action; the app validates and "
                "executes it separately. Never claim execution or observation of the aircraft. "
                "For missing or ambiguous details ask a concise clarification without tools. "
                "Do not replace on/off with toggle. Bare afterburner needs clarification; "
                "full afterburner is distinct from full throttle. For negated, conditional or "
                "multiple actions ask for one positive instruction without tools. "
                "For unsupported actions explain the limitation. Answer ordinary questions "
                "without tools. Never invent control IDs, switch values, or an aircraft state.",
            },
            {"role": "user", "content": text},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": MODELS[name].model_json_schema(),
                },
            }
            for name, description in DESCRIPTIONS.items()
        ],
        "tool_choice": "auto",
        "max_tokens": 1024,
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=45) as response:
            raw = response.read(65537)
    except (urllib.error.URLError, TimeoutError, OSError):
        return (
            "I couldn't reach the cloud interpreter. Please name one control and desired state. "
            "No command sent."
        )
    if stop.is_set():
        raise InterruptedError("Command cancelled during cloud interpretation.")
    return parse(raw)


def parse(raw: bytes) -> Intent | str:
    """Reject malformed, extra and multiple tool calls before dispatch."""
    try:
        if len(raw) > 65536:
            raise ValueError("Cloud interpretation exceeds size limit.")
        message = json.loads(raw)["choices"][0]["message"]
        calls = message.get("tool_calls", [])
        if not isinstance(calls, list):
            raise ValueError("Invalid cloud tool calls")
        if not calls:
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("No cloud interpretation")
            return content[:8000]
        if len(calls) != 1 or calls[0].get("type") != "function":
            raise ValueError("Only one action is supported")
        call = calls[0]["function"]
        name = call["name"]
        if not isinstance(name, str) or name not in MODELS:
            raise ValueError("Unknown cloud tool")
        arguments = call["arguments"]
        if not isinstance(arguments, str):
            raise ValueError("Invalid cloud arguments")
        return MODELS[name].model_validate_json(arguments)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return (
            "I couldn't resolve that into one supported action. "
            "Please clarify the control and desired state. No command sent."
        )
