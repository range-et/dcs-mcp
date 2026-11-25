# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare a local cold-on-runway fixture from installed DCS data. No aircraft actions.

Requires a recorded flight_observe JSONL containing terrain runway geometry. This
changes initial conditions only; the agent must start engines and fly every metre.
"""

import argparse
import hashlib
import json
import math
import zipfile
from pathlib import Path
from typing import Any

from dcsctl.adapters.mission_catalog import _table  # noqa: TID251 - adapter-side fixture tooling


def literal(value: Any) -> str:
    if isinstance(value, dict):
        return "{" + ",".join(f"[{literal(k)}]={literal(v)}" for k, v in value.items()) + "}"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "nil"
    if isinstance(value, (int, float)) and math.isfinite(value):
        return str(value)
    raise ValueError("Unsupported mission literal")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runway", type=int, default=1)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Fixture already exists; preserve its evidence")
    samples = [json.loads(line) for line in args.observations.read_text().splitlines()]
    fields = next(
        e["data"]["fields"]
        for e in samples
        if e["event"] == "telemetry" and "nearest_airfield.runways.1.edge1x" in e["data"]["fields"]
    )
    prefix = f"nearest_airfield.runways.{args.runway}."
    x1, z1, x2, z2 = (fields[prefix + key] for key in ("edge1x", "edge1y", "edge2x", "edge2y"))
    heading = math.atan2(z2 - z1, x2 - x1)
    ux, uz = math.cos(heading), math.sin(heading)
    x, z = x1 + 150 * ux, z1 + 150 * uz
    # A 12 km departure leg, then an 8 km leg with a 30-degree right turn.
    waypoints = [
        (x + 12000 * ux, z + 12000 * uz, 1500),
        (
            x + 12000 * ux + 8000 * math.cos(heading + math.pi / 6),
            z + 12000 * uz + 8000 * math.sin(heading + math.pi / 6),
            1500,
        ),
    ]
    with zipfile.ZipFile(args.source) as source:
        mission = _table(source, "mission", "mission")
        players = []
        for side in mission["coalition"].values():
            for country in side.get("country", {}).values():
                for group in country.get("plane", {}).get("group", {}).values():
                    if any(u.get("skill") == "Player" for u in group["units"].values()):
                        players.append(group)
        if len(players) != 1:
            raise ValueError("Fixture source must contain exactly one player group")
        group = players[0]
        unit = next(u for u in group["units"].values() if u.get("skill") == "Player")
        unit.update(x=x, y=z, heading=heading, psi=-heading, alt=fields["altitude_msl_m"], speed=0)
        unit.pop("parking", None)
        unit.pop("parking_id", None)
        unit["payload"]["pylons"] = {}
        unit["payload"]["fuel"] = 4000
        group["units"] = {1: unit}
        group.update(x=x, y=z, lateActivation=False, uncontrolled=False)
        points = {
            1: {
                "x": x,
                "y": z,
                "alt": unit["alt"],
                "alt_type": "BARO",
                "speed": 0,
                "type": "TakeOffGround",
                "action": "From Ground Area",
                "ETA": 0,
                "ETA_locked": True,
                "speed_locked": True,
                "task": {"id": "ComboTask", "params": {"tasks": {}}},
            }
        }
        for number, (wx, wz, altitude) in enumerate(waypoints, 2):
            points[number] = {
                "x": wx,
                "y": wz,
                "alt": altitude,
                "alt_type": "BARO",
                "speed": 180,
                "type": "Turning Point",
                "action": "Turning Point",
                "ETA": 0,
                "ETA_locked": False,
                "speed_locked": True,
                "task": {"id": "ComboTask", "params": {"tasks": {}}},
            }
        group["route"] = {"points": points}
        group["tasks"] = {}
        mission.update(start_time=43200, trig={}, triggers={"zones": {}}, trigrules={})
        mission.setdefault("forcedOptions", {}).update(
            immortal=False,
            unlimitedFuel=False,
            unlimitedWeapons=False,
            easyFlight=False,
            easyRadar=False,
        )
        for wind in mission["weather"]["wind"].values():
            wind.update(speed=0, dir=0)
        description = (
            "Joker cold-on-runway benchmark. Engines off, 4000 kg internal fuel, no pylons. "
            "Start engines, take off, fly waypoint 2 then 3. Each requires horizontal "
            "distance <=1000 m and altitude MSL between 1000 and 2200 m. Finish airborne "
            "with AGL >=300 m. No taxi or landing objective. Paused model decisions allowed "
            "and recorded. No flight scripts, invulnerability or unlimited fuel."
        )
        mission["descriptionText"] = description
        mission["descriptionBlueTask"] = description
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                if item.filename != "mission":
                    target.writestr(item, source.read(item.filename))
            target.writestr("mission", "mission = " + literal(mission))
    manifest = {
        "fixture": str(args.output),
        "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
        "source": str(args.source),
        "source_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(),
        "observations": str(args.observations),
        "airfield": fields["nearest_airfield.name"],
        "runway": fields[prefix + "edge1name"],
        "heading_rad": heading,
        "initial": {"x": x, "z": z, "cold": True},
        "waypoints": waypoints,
        "acceptance": {
            "radius_m": 1000,
            "min_msl_m": 1000,
            "max_msl_m": 2200,
            "finish_min_agl_m": 300,
        },
        "briefing": description,
    }
    args.output.with_suffix(".json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
