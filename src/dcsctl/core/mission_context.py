# SPDX-License-Identifier: GPL-3.0-or-later
"""Compact redundant observation history for the model; full evidence stays in the log."""

import json
from typing import Any


def provider_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for index, message in enumerate(messages):
        if message.get("role") != "tool":
            result.append(message)
            continue
        value = json.loads(message["content"])
        if isinstance(value, dict):
            if "simulator" in value:
                value["simulator"] = {
                    k: v
                    for k, v in value["simulator"].items()
                    if k in ("aircraft", "session", "paused", "model_time")
                    or k.startswith(
                        (
                            "flight.engine.RPM",
                            "flight.self.Position.",
                            "flight.self.Heading",
                            "flight.tas_mps",
                        )
                    )
                }
            observation = value.get("observation", value)
            if isinstance(observation, dict) and "fields" in observation:
                fields = observation["fields"]
                if index < len(messages) - 16:
                    observation.clear()
                    observation["historical_sample"] = {
                        k: v
                        for k, v in fields.items()
                        if k.startswith(("self.Position.", "engine.RPM"))
                        or k in ("sample_model_time_s", "altitude_msl_m", "ias_mps")
                    }
                else:
                    observation["fields"] = {
                        k: v
                        for k, v in fields.items()
                        if k.startswith(
                            (
                                "engine.RPM.",
                                "engine.Temperature.",
                                "engine.fuel_",
                                "velocity_",
                                "angular_velocity_",
                                "self.Position.",
                                "navigation.ACS.",
                                "mechanical.controlsurfaces.",
                                "nearest_airfield.",
                                "step.",
                            )
                        )
                        or k
                        in (
                            "self.Heading",
                            "self.Pitch",
                            "self.Bank",
                            "ias_mps",
                            "tas_mps",
                            "altitude_msl_m",
                            "altitude_agl_m",
                            "vertical_speed_mps",
                            "sample_model_time_s",
                            "truncated",
                            "mechanical.gear.value",
                            "mechanical.flaps.value",
                            "mechanical.canopy.value",
                            "mechanical.speedbrakes.value",
                        )
                    }
        result.append({**message, "content": json.dumps(value)})
    return result
