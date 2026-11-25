# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional Cactus/Needle interpreter. Returns proposals; never dispatches actions."""

import importlib
import json
import math
import os
from functools import lru_cache
from typing import Any

from dcsctl.core.natural_commands import DESCRIPTIONS, MODELS, Intent, UncertainIntentError


@lru_cache(maxsize=16)
def _client(aircraft: str) -> Any:
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    module = importlib.import_module("cactus")
    tools = [
        {"name": name, "description": description, "parameters": MODELS[name].model_json_schema()}
        for name, description in DESCRIPTIONS.items()
    ]
    return module.Cactus(
        tools=tools,
        auto_date=False,
        stateless=True,
        system=f"You interpret requests for a {aircraft} flight simulator. "
        "Call tools for requested actions or control listings, not questions or explanations. "
        "Do not invent missing arguments. Do not execute anything. Use only the supplied tools.",
    )


def recognize(aircraft: str, text: str) -> Intent | None:
    """Pass the user's actual language to Needle; model output is only a typed proposal."""
    result = _client(aircraft).complete(text)
    if not isinstance(result, dict):
        raise ValueError("Invalid local model response")
    confidence = result.get("confidence")
    if (
        result.get("success") is not True
        or not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not math.isfinite(confidence)
        or not 0.1 <= confidence <= 1
        or result.get("suppressed_calls")
        or not isinstance(result.get("validation", {}), dict)
        or any(result.get("validation", {}).values())
    ):
        raise ValueError("Local model was uncertain")
    calls = result.get("function_calls", [])
    if calls == []:
        return None
    if result.get("type") != "call" or not isinstance(calls, list) or len(calls) != 1:
        raise ValueError("One command at a time is supported")
    call = calls[0]
    if (
        not isinstance(call, dict)
        or not isinstance(call.get("name"), str)
        or call["name"] not in MODELS
    ):
        raise ValueError("Unknown local tool")
    arguments = call.get("arguments")
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    intent = MODELS[call["name"]].model_validate(arguments)
    if confidence < 0.75:
        raise UncertainIntentError(intent)
    return intent
