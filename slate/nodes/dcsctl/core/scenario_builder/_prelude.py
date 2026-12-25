# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand DCS Caucasus .miz scenario builder for installed modules."""

CAUCASUS_AIRFIELDS: dict[str, dict[str, float | int]] = {
    "vaziani": {"airdrome_id": 31, "x": -319340.84, "y": 903865.75, "alt": 465.0, "heading": -1.02},
    "batumi": {"airdrome_id": 20, "x": -220592.33, "y": 564391.97, "alt": 13.0, "heading": 0.59},
    "kobuleti": {"airdrome_id": 24, "x": -317948.0, "y": 635697.0, "alt": 18.0, "heading": 1.18},
}

TIME_PRESETS_S: dict[str, int] = {
    "dawn": 21600,
    "morning": 32400,
    "noon": 43200,
    "sunset": 66600,
    "night": 79200,
}

METERS_PER_NM = 1852.0
METERS_PER_FOOT = 0.3048

START_MODE_WP: dict[str, tuple[str, str, float | None, float]] = {
    "cold": ("TakeOffParking", "From Parking Area", None, 0.0),
    "hot": ("TakeOffParkingHot", "From Parking Area Hot", None, 0.0),
    "runway": ("TakeOff", "From Runway", None, 0.0),
    "airborne": ("Turning Point", "Turning Point", 4500.0, 210.0),
}
