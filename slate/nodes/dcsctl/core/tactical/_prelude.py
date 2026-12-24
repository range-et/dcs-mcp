# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure DCS tactical picture models, BRA/clock geometry, GCI brevity, and divert fuel math."""

METERS_PER_NM = 1852.0
FEET_PER_METER = 3.28084
DCS_EVENT_NAMES: dict[int, str] = {1: "SHOT", 2: "HIT", 8: "DEAD"}
GROUP_CALLSIGNS: tuple[str, ...] = ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot")
