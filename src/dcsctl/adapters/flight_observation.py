# SPDX-License-Identifier: GPL-3.0-or-later
"""Fresh ownship observations from the existing hook, with explicit units and provenance."""

import math
import re
from pathlib import Path
from typing import Any

from dcsctl.adapters import dcs_tools
from dcsctl.core.errors import InvalidInputError

UNITS = {
    "self.Position": "world coordinates in metres; x/z horizontal, y altitude",
    "self.LatLongAlt": "latitude/longitude degrees, altitude metres",
    "self.Heading": "radians clockwise from north",
    "self.Pitch": "radians, positive nose up",
    "self.Bank": "radians; verify sign from observed response",
    "engine.RPM": "percent",
    "engine.Temperature": "degrees Celsius",
    "engine.fuel_internal": "kg",
    "engine.fuel_external": "kg",
    "route": "world_point metres; speed_req m/s; point numbers as exported",
    "nearest_airfield": "static DCS terrain data; edge1/2 x/y are world x/z metres; course radians",
    "mechanical": "raw DCS state/normalized position; not proof of physical effect",
    "navigation": "raw documented DCS navigation data; do not assume missing fields",
    "aoa_raw/sideslip_raw": "unverified source units; installed API comments say radians, "
    "but live ground values exceed the angular range. Do not use as calibrated angles.",
    "suffixes": "_m metres; _mps metres/second; _rad radians; _radps radians/second",
}


def navigation_targets(fields: dict[str, Any]) -> list[dict[str, Any]]:
    """Geometry only, not steering, target selection or a controller."""
    required = ("self.Position.x", "self.Position.z", "self.Heading")
    if any(not isinstance(fields.get(k), (int, float)) for k in required):
        return []
    x, z, heading = (fields[k] for k in required)
    targets = []
    for key, tx in fields.items():
        match = re.fullmatch(r"route\.route\.(\d+)\.world_point\.x", key)
        if not match:
            continue
        prefix = key.removesuffix("x")
        tz = fields.get(prefix + "z")
        if not isinstance(tx, (int, float)) or not isinstance(tz, (int, float)):
            continue
        bearing = math.degrees(math.atan2(tz - z, tx - x)) % 360
        targets.append(
            {
                "export_number": int(match[1]),
                "x": tx,
                "z": tz,
                "altitude_msl_m": fields.get(prefix + "y"),
                "distance_m": math.hypot(tx - x, tz - z),
                "bearing_deg": bearing,
                "heading_error_deg": (bearing - math.degrees(heading) + 180) % 360 - 180,
            }
        )
    return sorted(targets, key=lambda item: item["export_number"])


def snapshot(profile: Path) -> dict[str, Any]:
    state = dcs_tools.identity(profile)
    fields: dict[str, Any] = {}
    for key, raw in state.items():
        if not key.startswith("flight."):
            continue
        if raw in ("true", "false"):
            value: Any = raw == "true"
        else:
            try:
                value = float(raw)
            except ValueError:
                value = raw
            if isinstance(value, float) and not math.isfinite(value):
                raise InvalidInputError("Non-finite flight observation.")
        fields[key.removeprefix("flight.")] = value
    if "sample_model_time_s" not in fields:
        raise InvalidInputError(
            "Flight observations unavailable; install the current hook and enter DCS."
        )
    return {
        "aircraft": state["aircraft"],
        "session": state["session"],
        "paused": state.get("paused") == "true",
        "source": "DCS exposed ownship Export API via dcsctl GUI hook",
        "fields": fields,
        "navigation_targets": navigation_targets(fields),
        "caveats": [
            "FC3 startup trials validated RPM, temperature and fuel mass. Other engine "
            "exports (FuelConsumption, HydraulicPressure, EngineStart) can be placeholder "
            "zeros; do not infer stopped engines from these fields. Stationary idle is normal."
        ],
        "units": UNITS,
    }


def with_mission_route(observation: dict[str, Any], briefing: dict[str, Any]) -> dict[str, Any]:
    """Geometry from the launched mission, separate from DCS's selected navigation mode."""
    fields = dict(observation.get("fields", {}))
    targets = []
    for player in briefing.get("players", []):
        if player["unit"].get("type") != observation.get("aircraft"):
            continue
        for point in player["route"]:
            if not all(isinstance(point.get(k), (int, float)) for k in ("x", "y", "alt")):
                continue
            temporary = {k: v for k, v in fields.items() if not k.startswith("route.")}
            temporary.update(
                {
                    "route.route.1.world_point.x": point["x"],
                    "route.route.1.world_point.z": point["y"],
                    "route.route.1.world_point.y": point["alt"],
                }
            )
            metrics = navigation_targets(temporary)
            if metrics:
                metric = metrics[0]
                metric.pop("export_number")
                targets.append(
                    {
                        **metric,
                        "mission_number": point["number"],
                        "type": point.get("type"),
                        "unit": player["unit"].get("name"),
                    }
                )
    return {
        **observation,
        "mission_targets": targets,
        "mission_targets_source": "Player route from launched .miz; not autopilot selection",
    }
