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
    AircraftModule(
        "FA-18C",
        FA18,
        (
            ("gear.up", "Landing Gear Control Handle - UP"),
            ("gear.down", "Landing Gear Control Handle - DOWN"),
            ("flaps.up", "FLAP Switch - AUTO"),
            ("flaps.landing", "FLAP Switch - FULL"),
            ("airbrake.extend", "Speed Brake Switch - EXTEND"),
            ("airbrake.retract", "Speed Brake Switch - RETRACT"),
        ),
        (
            ("taxi", "LDG_TAXI_SW", 1, 2),
            ("anti_collision", "STROBE_SW", 1, 2),
            ("position", "POSITION_DIMMER", 0, 65535),
        ),
    ),
    AircraftModule(
        "F-16C",
        F16,
        (
            ("gear.up", "LG Handle - UP"),
            ("gear.down", "LG Handle - DN"),
            ("airbrake.extend", "SPD BRK Switch - Aft/EXTEND (Momentary)"),
            ("airbrake.retract", "SPD BRK Switch - Fwd/RETRACT"),
        ),
        (
            ("anti_collision", "ANTI_COLL_LIGHT_KNB", 0, 1),
            ("wing", "POS_WING_TAIL_LIGHT_SW", 1, 2),
            ("fuselage", "POS_FUSELAGE_LIGHT_SW", 1, 2),
        ),
    ),
    AircraftModule(
        "A-4E-C",
        A4E,
        (
            ("gear.up", "Landing Gear Handle - UP"),
            ("gear.down", "Landing Gear Handle - DOWN"),
            ("flaps.up", "Flap Handle - UP"),
            ("flaps.landing", "Flap Handle - DOWN"),
        ),
        (("anti_collision", "LIGHT_EXT_ANTICOLL", 0, 1),),
    ),
    AircraftModule(
        "F-22A",
        F22,
        (
            ("gear.up", "Landing Gear Up"),
            ("gear.down", "Landing Gear Down"),
            ("airbrake.extend", "Airbrake On"),
            ("airbrake.retract", "Airbrake Off"),
        ),
        (("navigation", "NAV_LIGHTS_SW", 0, 1),),
    ),
)
SUPPORTED = frozenset(aircraft for module in MODULES for aircraft in module.aircraft)
