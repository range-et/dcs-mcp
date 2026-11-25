# SPDX-License-Identifier: GPL-3.0-or-later
"""Independently assess recorded DCS telemetry against a predeclared fixture.

Does not trust model success claims and never controls the simulator. Reads both
the continuous sampler and tool observations so paused snapshots are retained.
"""

import argparse
import itertools
import json
import math
from pathlib import Path
from typing import Any


def evaluate(  # noqa: PLR0912 - independent lifecycle and telemetry acceptance gates
    events: list[dict[str, Any]], fixture: dict[str, Any]
) -> dict[str, Any]:
    samples = []
    hashes = []
    cleanup = False
    for event in events:
        data = event["data"]
        if event["event"] == "telemetry":
            samples.append(data)
        if event["event"] == "tool_result":
            value = data["result"]
            if isinstance(value, dict):
                if data["name"] == "mission_start" and "briefing" in value:
                    hashes.append(value["briefing"]["sha256"])
                if "observation" in value:
                    samples.append(value["observation"])
                elif "fields" in value:
                    samples.append(value)
        if event["event"] == "cleanup":
            cleanup = data.get("status") == "closed"
    if not samples:
        return {"passed": False, "reason": "No simulator telemetry"}
    sessions = {s["session"] for s in samples}
    if len(sessions) != 1:
        return {
            "passed": False,
            "reason": "Multiple simulator sessions",
            "sessions": sorted(sessions),
        }
    samples.sort(key=lambda sample: sample["fields"]["sample_model_time_s"])
    fields = [s["fields"] for s in samples]
    criteria = fixture["acceptance"]
    first, last = fields[0], fields[-1]
    cold = all(first.get("engine.RPM." + side, math.inf) < 1 for side in ("left", "right"))
    stationary = first.get("tas_mps", math.inf) < 1
    started = any(
        all(s.get("engine.RPM." + side, 0) > 60 for side in ("left", "right")) for s in fields
    )
    airborne = any(s.get("altitude_agl_m", 0) > 50 and s.get("ias_mps", 0) > 60 for s in fields)
    gates = []
    cursor = 0
    for wx, wz, _ in fixture["waypoints"]:
        candidates = []
        crossed = None
        for index in range(cursor, len(fields)):
            sample = fields[index]
            distance = math.hypot(sample["self.Position.x"] - wx, sample["self.Position.z"] - wz)
            altitude = sample["altitude_msl_m"]
            candidates.append(distance)
            if (
                distance <= criteria["radius_m"]
                and criteria["min_msl_m"] <= altitude <= criteria["max_msl_m"]
            ):
                crossed = {
                    "sample": index,
                    "model_time_s": sample["sample_model_time_s"],
                    "distance_m": distance,
                    "altitude_msl_m": altitude,
                }
                cursor = index + 1
                break
        gates.append(
            {
                "x": wx,
                "z": wz,
                "crossing": crossed,
                "closest_eligible_search_distance_m": min(candidates, default=None),
            }
        )
        if crossed is None:
            break
    finish_airborne = last.get("altitude_agl_m", 0) >= criteria["finish_min_agl_m"]
    gate_pass = len(gates) == len(fixture["waypoints"]) and all(g["crossing"] for g in gates)
    times = sorted({s["sample_model_time_s"] for s in fields})
    gaps = [b - a for a, b in itertools.pairwise(times)]
    identity = hashes == [fixture["sha256"]] and len(sessions) == 1
    return {
        "passed": bool(
            identity
            and cold
            and stationary
            and started
            and airborne
            and gate_pass
            and finish_airborne
            and cleanup
        ),
        "fixture_matches_single_session": identity,
        "initial_cold": cold,
        "initial_stationary": stationary,
        "both_engines_started": started,
        "takeoff_observed": airborne,
        "gates": gates,
        "finished_airborne": finish_airborne,
        "cleanup_closed": cleanup,
        "samples": len(samples),
        "sessions": sorted(sessions),
        "simulator_seconds": times[-1] - times[0],
        "max_sample_gap_sim_seconds": max(gaps, default=0),
        "final": {
            k: last.get(k)
            for k in (
                "altitude_agl_m",
                "altitude_msl_m",
                "ias_mps",
                "self.Pitch",
                "self.Bank",
                "vertical_speed_mps",
            )
        },
        "step_calls": sum(
            e["event"] == "tool_request" and e["data"].get("name") == "flight_step" for e in events
        ),
        "intervention_note": "Assess operator/other-client interventions separately; "
        "telemetry cannot prove their absence.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    events = [json.loads(line) for line in args.log.read_text().splitlines()]
    result = evaluate(events, json.loads(args.fixture.read_text()))
    if args.output:
        args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
