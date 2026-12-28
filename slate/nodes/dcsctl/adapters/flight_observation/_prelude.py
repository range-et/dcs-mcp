# SPDX-License-Identifier: GPL-3.0-or-later
"""Fresh ownship observations from the existing hook, with explicit units and provenance."""

UNITS = {
    "self.Position": "world coordinates in metres; x/z horizontal, y altitude",
    "self.LatLongAlt": "latitude/longitude degrees, altitude metres",
    "self.Heading": "radians clockwise from north",
    "self.Pitch": "radians, positive nose up",
    "self.Bank": "radians; verify sign from observed response",
    "engine.RPM": "percent",
    "engine.Temperature": "degrees Celsius",
    "engine.fuel_internal": "kg (FC3) or 0..1 internal fuel fraction (clickable modules like F/A-18C)",
    "engine.fuel_external": "kg",
    "route": "world_point metres; speed_req m/s; point numbers as exported",
    "nearest_airfield": "static DCS terrain data; edge1/2 x/y are world x/z metres; course radians",
    "carrier": "nearest friendly carrier within 2 nm (when object export allowed): "
    "rel_fwd_m/rel_right_m/rel_alt_m in ship body frame metres, heading_deg degrees true, speed_mps m/s",
    "mechanical": "raw DCS state/normalized position; not proof of physical effect",
    "navigation": "raw documented DCS navigation data; do not assume missing fields",
    "aoa_raw/sideslip_raw": "unverified source units; installed API comments say radians, "
    "but live ground values exceed the angular range. Do not use as calibrated angles.",
    "suffixes": "_m metres; _mps metres/second; _rad radians; _radps radians/second",
}
