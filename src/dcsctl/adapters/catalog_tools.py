# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate model tools from every installed, writable aircraft control."""

import importlib
import json
import math
import os
import re
import threading
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

from dcsctl.adapters import bios, catalog_actions, native_commands
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.natural_commands import CatalogAction


@dataclass(frozen=True)
class Tool:
    source: Literal["native", "axis", "bios", "jester"]
    identifier: str
    interface: str
    label: str
    category: str
    value_schema: str = ""
    fixed: str | int | None = None
    unavailable: str = ""
    alias: str = ""

    @property
    def name(self) -> str:
        label = re.sub(r"[^a-z0-9]+", "_", self.label.lower()).strip("_")[:40]
        return self.alias or f"{self.source}_{label}_{self.interface}"

    def schema(self) -> dict[str, Any]:
        properties = {"value": json.loads(self.value_schema)} if self.value_schema else {}
        return {
            "name": self.name,
            "description": f"{self.label}. {self.category}.",
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            },
        }

    def proposal(self, arguments: Any) -> CatalogAction:
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object")
        expected = {"value"} if self.value_schema else set()
        if set(arguments) != expected or self.unavailable:
            raise ValueError("Unknown arguments or unavailable tool")
        value = arguments.get("value", self.fixed)
        if self.value_schema:
            spec = json.loads(self.value_schema)
            kind = spec["type"]
            if kind == "integer" and type(value) is not int:
                raise ValueError("Integer value required")
            if kind == "number" and (
                not isinstance(value, (float, int))
                or isinstance(value, bool)
                or not math.isfinite(value)
            ):
                raise ValueError("Finite numeric value required")
            if kind in ("number", "integer") and not spec["minimum"] <= value <= spec["maximum"]:
                raise ValueError("Value outside installed limits")
            if kind == "string" and (
                not isinstance(value, str) or not re.fullmatch(r"[ -~]{1,128}", value)
            ):
                raise ValueError("Single-line text required")
        return CatalogAction(
            source=self.source,
            identifier=self.identifier,
            interface=self.interface,
            value=value,
            label=self.label,
        )


def cached_bindings(profile: Path, aircraft: str) -> list[native_commands.Binding]:
    """Read an old inventory for discovery only; execution always requires a fresh catalogue."""
    path = profile / "dcsctl" / f"catalog-{aircraft}.tsv"
    if not path.is_file():
        return []
    data = path.read_text(encoding="utf-8")
    lines = data.splitlines()
    header = lines[0].split("\t") if lines else []
    if len(data) > 2_000_000 or len(header) != 3 or header[0] != "1" or header[2] != aircraft:
        raise InvalidInputError("Invalid cached aircraft catalogue")
    result = []
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) != 4 or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", fields[0]):
            raise InvalidInputError("Invalid cached control")
        result.append(native_commands.Binding(*fields))
    return result


def inventory(  # noqa: PLR0912 - enumerate native, BIOS and Jester interfaces
    profile: Path, aircraft: str
) -> tuple[Tool, ...]:
    """Include unavailable controls with reasons; only writable tools enter model selection."""
    tools: list[Tool] = []
    # Avoid a bridge request for a profile that has never installed the bridge.
    if not (profile / "dcsctl/status.txt").is_file():
        return ()
    try:
        bindings = native_commands.catalogue(profile, aircraft)
    except (DcsctlError, OSError):
        bindings = cached_bindings(profile, aircraft)
    for binding in bindings:
        axis = binding.identifier.startswith("axis_")
        label = {
            "Navigation lights": "Toggle navigation lights",
            "Anti-collision lights": "Toggle anti-collision lights",
            "Gear Light Near/Far/Off": "Cycle landing light near/far/off",
        }.get(binding.description, binding.description)
        tools.append(
            Tool(
                "axis" if axis else "native",
                binding.identifier,
                "axis" if axis else "bind",
                label,
                binding.category,
                json.dumps({"type": "number", "minimum": -1, "maximum": 1}) if axis else "",
                unavailable=binding.unavailable,
            )
        )
    if aircraft in catalog_actions.AIRCRAFT:
        catalog = bios.load_catalog(bios.definitions(profile), aircraft)
        for control in catalog.controls:
            for spec in control.inputs:
                label = control.description
                category = f"{control.category}; {control.identifier}; {control.control_type}"
                if spec.interface in ("set_state", "variable_step") and spec.max_value is not None:
                    minimum = -spec.max_value if spec.interface == "variable_step" else 0
                    values = json.dumps(
                        {"type": "integer", "minimum": minimum, "maximum": spec.max_value}
                    )
                    tools.append(
                        Tool("bios", control.identifier, spec.interface, label, category, values)
                    )
                    if spec.interface == "set_state" and spec.max_value == 1:
                        tools.append(
                            Tool(
                                "bios",
                                control.identifier,
                                "press",
                                f"Press {label}",
                                category,
                                fixed=1,
                            )
                        )
                elif spec.interface == "fixed_step":
                    for direction, value in (("Increase", "INC"), ("Decrease", "DEC")):
                        tools.append(
                            Tool(
                                "bios",
                                control.identifier,
                                spec.interface,
                                f"{direction} {label}",
                                category,
                                fixed=value,
                            )
                        )
                elif spec.interface == "action" and spec.argument:
                    tools.append(
                        Tool(
                            "bios",
                            control.identifier,
                            spec.interface,
                            f"{spec.argument} {label}",
                            category,
                            fixed=spec.argument,
                        )
                    )
                elif spec.interface == "set_string":
                    tools.append(
                        Tool(
                            "bios",
                            control.identifier,
                            spec.interface,
                            f"Enter text in {label}",
                            category,
                            json.dumps(
                                {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": 128,
                                    "pattern": r"^[ -~]{1,128}(?![\s\S])",
                                }
                            ),
                        )
                    )
                else:
                    tools.append(
                        Tool(
                            "bios",
                            control.identifier,
                            spec.interface,
                            label,
                            category,
                            unavailable="Installed interface has no supported argument schema",
                        )
                    )
    if aircraft in native_commands.F14:
        for binding in native_commands.jester_catalogue(aircraft):
            tools.append(
                Tool(
                    "jester",
                    binding.identifier,
                    "jester",
                    binding.description,
                    binding.category,
                    json.dumps(
                        {
                            "type": "number",
                            "minimum": 0 if binding.identifier == "10047" else -1,
                            "maximum": 1,
                            "description": "Heatblur encoded value; specify an explicit value, "
                            "never guess its meaning.",
                        }
                    ),
                )
            )
    unique = list(dict.fromkeys(tools))
    names = Counter(tool.name for tool in unique)
    return tuple(
        replace(tool, alias=f"{tool.name[:50]}_{index:05d}") if names[tool.name] > 1 else tool
        for index, tool in enumerate(unique)
    )


@lru_cache(maxsize=1)
def _embedder() -> Any:
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    return importlib.import_module("cactus").Cactus(tools=[], auto_date=False, stateless=True)


@lru_cache(maxsize=16000)
def _vector(text: str) -> tuple[float, ...]:
    values = _embedder().embed(text)
    if not values or not all(type(v) in (float, int) and math.isfinite(v) for v in values):
        raise ValueError("Invalid model embedding")
    length = math.hypot(*values)
    if not length or not math.isfinite(length):
        raise ValueError("Empty model embedding")
    return tuple(v / length for v in values)


def candidates(
    tools: tuple[Tool, ...], text: str, limit: int = 12, *, use_embeddings: bool = True
) -> tuple[Tool, ...]:
    """Retrieve bounded installed tools; embeddings are optional and provider-specific."""
    available = [tool for tool in tools if not tool.unavailable]
    all_words = set(re.findall(r"[a-z0-9]+", text.lower()))
    query_words = all_words - {
        "the",
        "a",
        "please",
        "can",
        "you",
        "turn",
        "on",
        "off",
        "open",
        "close",
        "set",
        "switch",
        "to",
        "in",
        "out",
        "up",
        "down",
        "enable",
        "disable",
        "extend",
        "retract",
        "select",
        "mode",
        "increase",
        "decrease",
        "raise",
        "lower",
        "activate",
        "deactivate",
        "engage",
        "disengage",
        "start",
        "stop",
    }
    directions = (
        (
            {"on", "enable", "engage", "activate", "start"},
            {"off", "disable", "disengage", "deactivate", "stop"},
        ),
        ({"open", "extend"}, {"close", "retract"}),
        ({"increase", "up", "raise"}, {"decrease", "down", "lower"}),
    )
    # Use the complete inventory for lexical retrieval before expensive model
    # embeddings. Specific control names should not embed thousands of unrelated
    # cockpit controls on the first request. No lexical match retains semantic search.
    overlaps = [
        len(query_words & set(re.findall(r"[a-z0-9]+", t.label.lower()))) for t in available
    ]
    best_overlap = max(overlaps, default=0)
    if best_overlap:
        available = [
            t for t, overlap in zip(available, overlaps, strict=True) if overlap == best_overlap
        ]

    def direction_score(words: set[str]) -> float:
        score = 0.0
        for positive, negative in directions:
            for wanted, opposite in ((positive, negative), (negative, positive)):
                if all_words & wanted and not all_words & opposite:
                    if words & wanted:
                        score += 0.8
                    elif words & opposite:
                        score -= 0.8
        return score

    scores = [
        (
            len(query_words & (words := set(re.findall(r"[a-z0-9]+", t.label.lower()))))
            + direction_score(words),
            t,
        )
        for t in available
    ]
    if use_embeddings:
        try:
            query = _vector(text)
            embedded_scores = []
            for tool in available:
                words = set(re.findall(r"[a-z0-9]+", tool.label.lower()))
                vector = _vector(f"{tool.label}. {tool.category}")
                similarity = sum(a * b for a, b in zip(query, vector, strict=True))
                overlap = len(words & query_words) / max(1, len(query_words))
                embedded_scores.append((similarity + 3 * overlap + direction_score(words), tool))
            scores = embedded_scores
        except (ImportError, RuntimeError, ValueError, OSError, AttributeError, TypeError):
            pass
    ranked = sorted(scores, key=lambda pair: pair[0], reverse=True)
    if not ranked:
        return ()
    return tuple(tool for score, tool in ranked[:limit] if score >= ranked[0][0] - 0.45)


@lru_cache(maxsize=32)
def _client(schemas: str) -> Any:
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    return importlib.import_module("cactus").Cactus(
        tools=json.loads(schemas), auto_date=False, stateless=True
    )


def recognize(profile: Path, aircraft: str, text: str) -> tuple[CatalogAction, bool] | None:
    selected = candidates(inventory(profile, aircraft), text)
    if not selected:
        return None
    result = _client(json.dumps([tool.schema() for tool in selected])).complete(text)
    if not isinstance(result, dict):
        return None
    confidence = result.get("confidence")
    validation = result.get("validation", {})
    if (
        result.get("success") is not True
        or result.get("type") != "call"
        or not isinstance(confidence, (int, float))
        or isinstance(confidence, bool)
        or not math.isfinite(confidence)
        or not 0.1 <= confidence <= 1
        or result.get("suppressed_calls")
        or not isinstance(validation, dict)
        or any(validation.values())
    ):
        return None
    calls = result.get("function_calls")
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        return None
    matches = [tool for tool in selected if tool.name == calls[0].get("name")]
    if len(matches) != 1:
        return None
    return matches[0].proposal(calls[0].get("arguments")), confidence < 0.75


def execute(
    profile: Path, aircraft: str, action: CatalogAction, stop: threading.Event, session: str
) -> str:
    matches = [
        t
        for t in inventory(profile, aircraft)
        if (t.source, t.identifier, t.interface, t.label)
        == (action.source, action.identifier, action.interface, action.label)
    ]
    if len(matches) != 1:
        raise InvalidInputError("The proposed control is no longer uniquely installed.")
    tool = matches[0]
    checked = tool.proposal({"value": action.value} if tool.value_schema else {})
    if checked != action:
        raise InvalidInputError("The proposed control arguments changed.")
    if action.source == "native":
        return native_commands.execute(
            profile, aircraft, action.identifier, True, stop, expected_session=session
        )
    if action.source in ("axis", "jester"):
        executor = (
            native_commands.execute_axis
            if action.source == "axis"
            else native_commands.execute_jester
        )
        return executor(
            profile,
            aircraft,
            action.identifier,
            float(str(action.value)),
            True,
            stop,
            expected_session=session,
        )
    result = catalog_actions.execute(
        profile,
        aircraft,
        action.identifier,
        action.interface,
        cast(str | int, action.value),
        True,
        stop,
        expected_session=session,
    )
    return f"{action.label}: {result['verification']}."
