# SPDX-License-Identifier: GPL-3.0-or-later
"""Aircraft families and reviewed semantic mappings, independent of transport or models."""

from dataclasses import dataclass

FC3 = frozenset(
    {
        "F-15C",
        "A-10A",
        "Su-25",
        "Su-25T",
        "Su-27",
        "Su-33",
        "J-11A",
        "MiG-29A",
        "MiG-29G",
        "MiG-29S",
    }
)
F14 = frozenset({"F-14A-135-GR", "F-14B", "F-14BU"})
P51 = frozenset({"P-51D", "P-51D-30-NA", "TF-51D"})
AFTERBURNING = (FC3 - {"A-10A", "Su-25", "Su-25T"}) | F14


@dataclass(frozen=True)
class AircraftModule:
    name: str
    aircraft: frozenset[str]
    native: tuple[tuple[str, str], ...]
    lights: tuple[tuple[str, str, int, int], ...]
    toggle_lights: bool = False
    verified_gear: bool = False
    throttle_axis: str = "axis_a2004cdnil"
    throttle_label: str = "Throttle Both"

    def command(self, semantic: str) -> str | None:
        return dict(self.native).get(semantic)

    def light(self, kind: str) -> tuple[str, int, int] | None:
        return {kind: (identifier, off, on) for kind, identifier, off, on in self.lights}.get(kind)


MODULES = (
    AircraftModule(
        "FC3",
        FC3,
        (
            ("airbrake.extend", "Airbrake On"),
            ("airbrake.retract", "Airbrake Off"),
            ("flaps.up", "Flaps Up"),
            ("flaps.landing", "Flaps Landing Position"),
            ("throttle.increase", "Throttle Step Up"),
            ("throttle.decrease", "Throttle Step Down"),
        ),
        (
            ("navigation", "Navigation lights", 0, 1),
            ("anti_collision", "Anti-collision lights", 0, 1),
            ("landing", "Gear Light Near/Far/Off", 0, 1),
        ),
        toggle_lights=True,
        verified_gear=True,
    ),
    AircraftModule(
        "P-51",
        P51,
        (
            ("gear.up", "Landing Gear Up"),
            ("gear.down", "Landing Gear Down"),
            ("flaps.up", "Flaps Up"),
            ("flaps.landing", "Flaps Down"),
        ),
        (
            ("landing", "LANDING_LIGHT", 0, 1),
            ("cockpit", "COCKPIT_LIGHTS", 0, 65535),
            ("wing", "WING_LTS", 1, 2),
            ("tail", "TAIL_LTS", 1, 2),
        ),
    ),
    AircraftModule(
        "F-14",
        F14,
        (
            ("gear.up", "Gears Up"),
            ("gear.down", "Gears Down"),
            ("flaps.up", "Flaps Up"),
            ("flaps.landing", "Flaps Down"),
            ("airbrake.extend", "Speed brake extend"),
            ("airbrake.retract", "Speed brake retract"),
        ),
        (
            ("taxi", "PLT_TAXI_LIGHT", 0, 1),
            ("anti_collision", "PLT_ANTICOL_LIGHT", 0, 1),
            ("wing", "PLT_POS_LIGHT_WING", 1, 2),
            ("tail", "PLT_POS_LIGHT_TAIL", 1, 2),
        ),
    ),
)
SUPPORTED = frozenset(aircraft for module in MODULES for aircraft in module.aircraft)


def module_for(aircraft: str) -> AircraftModule | None:
    """Unknown aircraft never inherit another module's commands."""
    return next((module for module in MODULES if aircraft in module.aircraft), None)
