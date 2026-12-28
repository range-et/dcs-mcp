# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapter loading DCS clickabledata.lua and dispatching 3D cockpit highlight commands."""

MAX_CLICKABLE_BYTES = 2_000_000
_CLICKABLE_LOCK = threading.Lock()
_CLICKABLE_CACHE: dict[tuple[str, str, str], tuple[ClickableSwitch, ...]] = {}
_HOTAS_SKIP: tuple[str, ...] = (
    "sensor control switch",
    "throttle designator",
    "gun trigger",
    "weapon release",
    "weapon select",
    "undesignate",
    "paddle",
    "trim",
    "castle",
    "china hat",
    "tms ",
    "dms ",
    "cms ",
    "pinky",
    "mic switch",
    "cage/uncage",
    "select sparrow",
    "select sidewinder",
    "select amraam",
    "select gun",
)
