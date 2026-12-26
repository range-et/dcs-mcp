# SPDX-License-Identifier: GPL-3.0-or-later
"""Aircraft-agnostic power presets and modular Flight Engineer assist."""

PowerMode = Literal[
    "combat",
    "takeoff",
    "climb",
    "max_continuous",
    "cruise",
    "approach",
    "radiators_auto",
    "radiators_open",
    "idle",
]
EngineActionKind = Literal["none", "radiators_open", "radiators_auto", "advisory"]

# (control_query, value, note) tuples following Chuck's Guide Merlin prop/throttle order.
WARBIRD_PRESET_SPECS: dict[PowerMode, tuple[tuple[tuple[str, int | float | None, str], ...], str]] = {
    "combat": (
        (
            ("Propeller RPM", 65535, "3000 RPM first"),
            ("Mixture Control", 1, "RUN"),
            ("Coolant Control", 2, "AUTO"),
            ("Oil Control", 2, "AUTO"),
            ("Throttle Both", -1.0, "WEP 67 inHg"),
        ),
        "Warbird combat/WEP: 3000 RPM -> 67 inHg, radiators AUTO (5-min limit).",
    ),
    "takeoff": (
        (
            ("Propeller RPM", 65535, "3000 RPM"),
            ("Mixture Control", 1, "RUN"),
            ("Coolant Control", 2, "AUTO"),
            ("Oil Control", 2, "AUTO"),
            ("Throttle Both", -0.82, "61 inHg"),
        ),
        "Warbird takeoff/MIL: 3000 RPM -> 61 inHg, radiators AUTO.",
    ),
    "climb": (
        (
            ("Throttle Both", -0.55, "46 inHg first"),
            ("Propeller RPM", 54000, "2700 RPM"),
            ("Coolant Control", 2, "AUTO"),
            ("Oil Control", 2, "AUTO"),
        ),
        "Warbird climb: 46 inHg -> 2700 RPM, radiators AUTO.",
    ),
    "max_continuous": (
        (
            ("Throttle Both", -0.55, "46 inHg first"),
            ("Propeller RPM", 54000, "2700 RPM"),
            ("Coolant Control", 2, "AUTO"),
            ("Oil Control", 2, "AUTO"),
        ),
        "Warbird max continuous: 46 inHg -> 2700 RPM, radiators AUTO.",
    ),
    "cruise": (
        (
            ("Throttle Both", -0.20, "30-36 inHg first"),
            ("Propeller RPM", 42000, "2350 RPM"),
            ("Coolant Control", 2, "AUTO"),
            ("Oil Control", 2, "AUTO"),
        ),
        "Warbird cruise: 30-36 inHg -> 2350 RPM, radiators AUTO.",
    ),
    "approach": (
        (
            ("Propeller RPM", 54000, "2700 RPM"),
            ("Coolant Control", 2, "AUTO"),
            ("Oil Control", 2, "AUTO"),
        ),
        "Warbird approach: 2700 RPM ready for go-around, radiators AUTO.",
    ),
    "radiators_auto": (
        (("Coolant Control", 2, "AUTO"), ("Oil Control", 2, "AUTO")),
        "Coolant and oil radiators set AUTO.",
    ),
    "radiators_open": (
        (("Coolant Control", 3, "OPEN"), ("Oil Control", 3, "OPEN")),
        "Coolant and oil radiators opened for cooling.",
    ),
    "idle": (
        (("Throttle Both", 1.0, "flight idle"), ("Mixture Control", 1, "RUN")),
        "Flight idle (mixture kept RUN).",
    ),
}
