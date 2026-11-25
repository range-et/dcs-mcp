# SPDX-License-Identifier: GPL-3.0-or-later
"""Render recorded flight evidence; optional matplotlib dependency, no simulator access."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    events = [json.loads(line) for line in args.log.read_text().splitlines()]
    samples = [e["data"]["fields"] for e in events if e["event"] == "telemetry"]
    fixture = json.loads(args.fixture.read_text())
    origin = fixture["initial"]
    east = [(s["self.Position.z"] - origin["z"]) / 1000 for s in samples]
    north = [(s["self.Position.x"] - origin["x"]) / 1000 for s in samples]
    times = [s["sample_model_time_s"] for s in samples]
    fig = plt.figure(figsize=(11, 6.5), layout="constrained")
    grid = fig.add_gridspec(2, 2, width_ratios=(1, 1.6))
    track = fig.add_subplot(grid[:, 0])
    altitude = fig.add_subplot(grid[0, 1])
    speed = fig.add_subplot(grid[1, 1])
    track.plot(east, north, color="#1765a3", linewidth=2)
    track.scatter([0], [0], marker="^", color="#1765a3", s=60, label="Cold start")
    for index, (x, z, _) in enumerate(fixture["waypoints"], 1):
        ex, ny = (z - origin["z"]) / 1000, (x - origin["x"]) / 1000
        track.add_patch(
            Circle(
                (ex, ny),
                fixture["acceptance"]["radius_m"] / 1000,
                facecolor="#d8efdf",
                edgecolor="#237b45",
                alpha=0.8,
            )
        )
        track.text(ex, ny, str(index), ha="center", va="center", weight="bold")
    track.set(
        xlabel="East from start (km)", ylabel="North from start (km)", title="Recorded trajectory"
    )
    track.set_aspect("equal", adjustable="datalim")
    track.legend(loc="lower left")
    altitude.axhspan(
        fixture["acceptance"]["min_msl_m"],
        fixture["acceptance"]["max_msl_m"],
        color="#d8efdf",
        label="Waypoint altitude band",
    )
    altitude.plot(times, [s["altitude_msl_m"] for s in samples], color="#1765a3", linewidth=2)
    altitude.set(ylabel="Altitude MSL (m)", title="Cold start and climb")
    altitude.legend(loc="lower right")
    speed.plot(times, [s["ias_mps"] for s in samples], color="#ae6214", linewidth=2)
    speed.set(
        xlabel="Simulator time (seconds)",
        ylabel="Indicated airspeed (m/s)",
        title="Measured airspeed",
    )
    for axis in (track, altitude, speed):
        axis.grid(alpha=0.2)
        axis.spines[["top", "right"]].set_visible(False)
    fig.suptitle(
        "Joker: cold start, takeoff and waypoint flight\n"
        "Stepped simulation; model chooses every control",
        fontsize=15,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    main()
