# SPDX-License-Identifier: GPL-3.0-or-later
"""The evaluator must reject a model's unearned success and wrong route/fixture evidence."""

import itertools
import runpy
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
evaluate = runpy.run_path(str(REPO / "scripts/evaluate_waypoint_run.py"))["evaluate"]
literal = runpy.run_path(str(REPO / "scripts/prepare_cold_waypoint.py"))["literal"]


def sample(t: float, x: float, rpm: float, altitude: float) -> dict[str, Any]:
    return {
        "event": "telemetry",
        "data": {
            "session": "one",
            "fields": {
                "sample_model_time_s": t,
                "self.Position.x": x,
                "self.Position.z": 0,
                "engine.RPM.left": rpm,
                "engine.RPM.right": rpm,
                "tas_mps": 0 if t == 0 else 150,
                "ias_mps": 0 if t == 0 else 150,
                "altitude_msl_m": altitude,
                "altitude_agl_m": altitude - 40,
            },
        },
    }


@pytest.mark.parametrize(
    "failure",
    [
        "none",
        "claim_only",
        "wrong_hash",
        "hot",
        "wrong_order",
        "wrong_altitude",
        "no_shutdown",
        "session_change",
    ],
)
def test_independent_acceptance_gates(failure: str) -> None:
    fixture = {
        "sha256": "expected",
        "waypoints": [[1000, 0, 1500], [2000, 0, 1500]],
        "acceptance": {
            "radius_m": 100,
            "min_msl_m": 1000,
            "max_msl_m": 2200,
            "finish_min_agl_m": 300,
        },
    }
    first = sample(0, 0, 67 if failure == "hot" else 0, 42)
    second = sample(10, 1000, 67, 100 if failure == "wrong_altitude" else 1500)
    third = sample(20, 2000, 67, 1500)
    if failure == "wrong_order":
        second["data"]["fields"]["sample_model_time_s"] = 30
    if failure == "session_change":
        third["data"]["session"] = "two"
    events = [
        {
            "event": "tool_result",
            "data": {
                "name": "mission_start",
                "result": {
                    "briefing": {"sha256": "wrong" if failure == "wrong_hash" else "expected"}
                },
            },
        },
        first,
        second,
        third,
        {
            "event": "cleanup",
            "data": {"status": "failed" if failure == "no_shutdown" else "closed"},
        },
        {"event": "run_end", "data": {"outcome": "completed"}},
    ]
    if failure == "claim_only":
        events = events[-1:]
    result = evaluate(events, fixture)
    assert result["passed"] is (failure == "none")
    if failure == "session_change":
        assert result["reason"] == "Multiple simulator sessions"
        assert "gates" not in result


def test_fixture_serializes_data_only() -> None:
    from dcsctl.core.lua_data import parse  # noqa: PLC0415

    data = {"text": "line one\nline two", 1: False, "nil": None, "x": -1.2, "nested": {}}
    assert parse("return " + literal(data)).value == data
    with pytest.raises(ValueError, match="Unsupported"):
        literal(object())


@pytest.mark.parametrize("order", list(itertools.permutations(range(4))))
def test_evaluation_uses_sample_time_not_writer_order(order: tuple[int, ...]) -> None:
    fixture = {
        "sha256": "x",
        "waypoints": [[1000, 0, 1500], [2000, 0, 1500]],
        "acceptance": {
            "radius_m": 100,
            "min_msl_m": 1000,
            "max_msl_m": 2200,
            "finish_min_agl_m": 300,
        },
    }
    samples = [
        sample(0, 0, 0, 42),
        sample(10, 1000, 67, 1500),
        sample(20, 2000, 67, 1500),
        sample(30, 3000, 67, 42),
    ]
    events = [
        {
            "event": "tool_result",
            "data": {"name": "mission_start", "result": {"briefing": {"sha256": "x"}}},
        }
    ]
    for i in order:
        entry = samples[i]
        if i % 2:
            entry = {
                "event": "tool_result",
                "data": {"name": "flight_step", "result": {"observation": entry["data"]}},
            }
        events.append(entry)
    events.append({"event": "cleanup", "data": {"status": "closed"}})
    result = evaluate(events, fixture)
    assert all(g["crossing"] for g in result["gates"])
    assert result["initial_cold"]
    assert result["finished_airborne"] is False
    assert result["final"]["altitude_agl_m"] == 2
