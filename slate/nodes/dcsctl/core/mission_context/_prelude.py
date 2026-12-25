# SPDX-License-Identifier: GPL-3.0-or-later
"""Compact redundant observation history for the model; full evidence stays in the log."""

RECENT_PREFIXES = (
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
RECENT_KEYS = {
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
}
