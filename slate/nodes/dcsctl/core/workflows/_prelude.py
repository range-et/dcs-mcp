# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only manual-grounded aircraft workflow protocols; models choose actions from telemetry."""

PROTOCOL_NOTE = (
    "Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls. "
    "Observe telemetry_checks via flight_observe or read_telemetry before and after each action, "
    "and issue at most one mission-changing command per turn."
)

# Chuck's Guide workflow rows:
# (workflow_id, aircraft_family, title, summary, tags, ((phase, instruction, control_queries, telemetry_checks), ...))
CHUCKS_EXTRA_ROWS: tuple[
    tuple[
        str,
        str,
        str,
        str,
        tuple[str, ...],
        tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...],
    ],
    ...,
] = (
    (
        "engine_power",
        "P-51D",
        "P-51D Merlin V-1650 Power & Radiator Management",
        "WEP 67 inHg/3000 RPM (5 min), MIL 61/3000, Max Continuous/Climb 46/2700, Cruise 30-36/2350; increase RPM before throttle, decrease throttle before RPM, radiators AUTO (OPEN if coolant >115 C).",
        ("engine", "power", "rpm", "wep", "climb", "cruise", "radiator", "merlin", "combat"),
        (
            (
                "1. Prop RPM, Mixture & Radiators",
                "Set Mixture RUN, Coolant and Oil Radiators AUTO (OPEN if hot), Supercharger AUTO; advance Propeller RPM before increasing throttle, reduce throttle before decreasing RPM.",
                ("Propeller RPM", "Mixture Control", "Coolant Radiator", "Oil Radiator"),
                ("engine.RPM.left",),
            ),
        ),
    ),
    (
        "air_to_ground",
        "P-51D",
        "P-51D HVAR Rockets & Dive Bombing",
        "Arm bombs/rockets switches, set K-14 fixed sight mode, stabilize shallow dive, release ordnance, and recover cleanly.",
        ("ground", "ag", "bomb", "rocket", "hvar", "attack", "ccip"),
        (
            (
                "1. Arm Ordnance & Sight",
                "Select Rockets/Bombs Release Mode and Arm switches, set K-14 sight fixed reticle, dive on target, release, and pull out above fragmentation altitude.",
                ("Rockets", "Bomb", "Gun Safety"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "emergency_eject",
        "P-51D",
        "P-51D Bailout & Engine Overheat Emergency",
        "Open radiators full and cut power if overheating; for bailout pull Canopy Emergency Release and Eject (3x).",
        ("emergency", "eject", "bailout", "overheat", "canopy"),
        (
            (
                "1. Canopy Release & Bailout",
                "If engine fails or catches fire, pull Canopy Emergency Release Handle and trigger Eject (3 times).",
                ("Canopy Emergency", "Eject"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "air_to_ground",
        "F-16C_50",
        "F-16C Air-to-Ground CCIP / CCRP & TGP",
        "Select ICP A-G master mode, verify Master Arm and CAT I/III stores config, choose CCIP/CCRP on SMS, slew TGP/FCR, and pickle on solution.",
        ("ground", "ag", "ccip", "ccrp", "bomb", "tgp", "maverick", "harm", "sead"),
        (
            (
                "1. A-G Master Mode & Stores",
                "Press ICP Master Mode Button - A-G, verify MASTER ARM and STORES CONFIG CAT I/III, select CCIP/CCRP on SMS, and designate target.",
                ("ICP Master Mode Button - A-G", "MASTER ARM", "STORES CONFIG"),
                ("MASTER_ARM",),
            ),
        ),
    ),
    (
        "aar_refuel",
        "F-16C_50",
        "F-16C KC-135 Boom Air-to-Air Refueling",
        "Tune tanker TACAN A/A T/R, set AIR REFUEL Switch OPEN (verify RDY light), fly 290-310 KIAS stabilized astern, and take boom contact.",
        ("aar", "refuel", "tanker", "boom", "kc135"),
        (
            (
                "1. Open Slipway & Tanker Comms",
                "Set AIR REFUEL Switch OPEN, verify RDY light, call tanker intent to refuel on UHF/VHF, and hold director lights.",
                ("AIR REFUEL", "TACAN"),
                ("flight.ias_mps",),
            ),
        ),
    ),
    (
        "navigation_ils",
        "F-16C_50",
        "F-16C TACAN / ILS & Autopilot Navigation",
        "Press ICP 1 (T-ILS), enter TACAN channel and ILS frequency/course, select HSI TCN/ILS mode, and engage Pitch/Roll Autopilot as needed.",
        ("navigation", "nav", "ils", "tacan", "steerpoint", "autopilot"),
        (
            (
                "1. T-ILS & Autopilot",
                "Enter TACAN/ILS on ICP T-ILS page, select steerpoint or TCN/ILS on HSI, and engage AP Pitch/Roll switches if cruising.",
                ("ICP", "Autopilot", "HSI"),
                ("self.Heading",),
            ),
        ),
    ),
    (
        "emergency_eject",
        "F-16C_50",
        "F-16C Emergency Stores Jettison & Ejection",
        "Verify ejection seat safety ARMED; use Emergency Stores Jettison to drop heavy drag/stores or pull Ejection Handle / Eject (3x).",
        ("emergency", "eject", "jettison", "bailout"),
        (
            (
                "1. Seat Arm, Jettison & Eject",
                "Confirm Ejection Safety Lever ARMED; press Emergency Stores Jettison if required or pull Ejection Handle / Eject (3 times).",
                ("Ejection", "Jettison"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "air_to_ground",
        "FA-18C_hornet",
        "F/A-18C Air-to-Ground CCIP / AUTO & FLIR",
        "Select A/G Master Mode, arm Master Arm, configure weapon EFUZ/MFUZ and CCIP/AUTO on STORES DDI, slew ATFLIR/TDC, and release.",
        ("ground", "ag", "ccip", "ccrp", "auto", "bomb", "flir", "tgp", "harm", "maverick"),
        (
            (
                "1. A/G Mode & STORES Setup",
                "Press Master Mode A/G and set Master Arm ARM, configure weapon fuzing and delivery mode on STORES DDI, designate target, and pickle.",
                ("A/G", "Master Arm Switch - ARM", "TDC"),
                ("MASTER_ARM_SW",),
            ),
        ),
    ),
    (
        "aar_refuel",
        "FA-18C_hornet",
        "F/A-18C Drogue Air-to-Air Refueling",
        "Tune tanker TACAN A/A, set Refueling Probe Switch EXTEND, stabilize left observation then behind basket, and fly formation on pod.",
        ("aar", "refuel", "tanker", "drogue", "probe"),
        (
            (
                "1. Extend Probe & Rendezvous",
                "Set Probe Switch EXTEND, verify tanker TACAN A/A, call ready pre-contact, and fly smoothly into basket.",
                ("Probe", "TACAN"),
                ("flight.ias_mps",),
            ),
        ),
    ),
    (
        "navigation_ils",
        "FA-18C_hornet",
        "F/A-18C UFC TACAN / ICLS & ATC Cruise",
        "Enter TACAN and ICLS channels on UFC, box TCN/ILS on HSI, and toggle ATC auto-throttle for cruise speed or approach AoA hold.",
        ("navigation", "nav", "ils", "icls", "tacan", "atc", "autopilot"),
        (
            (
                "1. UFC TACAN/ICLS & ATC",
                "Select TCN and ILS on UFC, box on HSI, and engage Throttle ATC Switch for speed/AoA hold as appropriate.",
                ("UFC", "ATC", "Autopilot"),
                ("self.Heading",),
            ),
        ),
    ),
    (
        "emergency_eject",
        "FA-18C_hornet",
        "F/A-18C Emergency Jettison & Ejection",
        "Confirm Ejection Seat SAFE/ARMED lever ARMED; use Emergency Jettison button for drag/stores or pull Ejection Control Handle / Eject (3x).",
        ("emergency", "eject", "jettison", "bailout"),
        (
            (
                "1. Emergency Jettison & Ejection",
                "Verify Ejection Seat ARMED; press Emergency Jettison if ditching stores or pull Ejection Control Handle / Eject (3 times).",
                ("Ejection", "Jettison"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "takeoff",
        "F-14B",
        "F-14A/B Shore Runway Takeoff",
        "Wings AUTO (20 deg), full flaps, nosewheel steering ON, advance throttles smoothly (MIL F-14B; smooth MIL/AB on F-14A TF30), rotate ~140 kt, clean up gear and flaps.",
        ("takeoff", "departure", "runway", "shore", "tomcat"),
        (
            (
                "1. Wing Sweep AUTO, Flaps & Roll",
                "Verify Wing Sweep AUTO, set Flaps Down, disengage Parking Brake, advance throttles smoothly, rotate ~140 kt, then raise Gears Up and Flaps Up.",
                ("Wing Sweep Auto", "Flaps Down", "Gears Up", "Flaps Up"),
                ("ias_mps > 70", "mechanical.gear.value < 0.1"),
            ),
        ),
    ),
    (
        "engine_power",
        "F-14B",
        "F-14A/B Wing Sweep, Auto-Throttle & TF30/F110 Power",
        "Use Wing Sweep AUTO for BFM/cruise, BOMB (55 deg) for A/G or AAR stability, Auto-Throttle for CASE I approach; on F-14A TF30 avoid abrupt high-AoA throttle slams.",
        ("engine", "power", "sweep", "throttle", "tf30", "combat", "cruise", "climb"),
        (
            (
                "1. Wing Sweep & Throttle Mode",
                "Select Wing Sweep AUTO for maneuvering or BOMB for A/G/AAR, and toggle Auto Throttle only when stabilized on approach or cruise.",
                ("Wing Sweep", "Toggle Auto Throttle", "Throttle Both"),
                ("engine.RPM.left", "engine.RPM.right"),
            ),
        ),
    ),
    (
        "air_to_ground",
        "F-14B",
        "F-14A/B Air-to-Ground & Jester LANTIRN",
        "Select HUD A/G mode, Wing Sweep BOMB (55 deg), Master Arm ON, coordinate Jester for LANTIRN target designation/lasing, and release.",
        ("ground", "ag", "bomb", "ccip", "ccrp", "lantirn", "jester"),
        (
            (
                "1. A/G HUD, Wing Sweep BOMB & Arm",
                "Set HUD Mode A/G, Master Arm ON, Wing Sweep BOMB, and cue Jester for LANTIRN/A-G ordnance setup.",
                ("A/G", "Master arm on", "Wing Sweep"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "aar_refuel",
        "F-14B",
        "F-14A/B Drogue Air-to-Air Refueling",
        "Set Refuel Probe EXTEND, place Wing Sweep in BOMB/MAN (~55 deg) to stop sweep oscillations, trim fingertip, and plug basket.",
        ("aar", "refuel", "tanker", "drogue", "probe"),
        (
            (
                "1. Refuel Probe & Wing Sweep Stability",
                "Extend Refueling Probe, lock Wing Sweep BOMB/MAN for stability, call tanker, and fly smooth formation into basket.",
                ("Refuel", "Wing Sweep"),
                ("flight.ias_mps",),
            ),
        ),
    ),
    (
        "emergency_eject",
        "F-14B",
        "F-14A/B Emergency Jettison & Dual Ejection",
        "Verify Pilot/RIO ejection seats ARMED; command Jester eject or pull Ejection Handle / Eject (3x) if unrecoverable flat spin or fire.",
        ("emergency", "eject", "jettison", "bailout", "spin"),
        (
            (
                "1. Ejection & Jettison",
                "Verify Ejection Seat Safety ARMED; trigger Eject (3 times) or Jester eject RIO if departing aircraft.",
                ("Eject", "Jettison"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "carrier_launch",
        "A-4E-C",
        "A-4E-C Skyhawk Catapult Launch",
        "Taxi onto shuttle (no wing fold on A-4E), Flaps HALF, 6-8 deg nose-up trim, full MIL throttle, salute catapult, and clean up gear/flaps.",
        ("carrier", "launch", "catapult", "salute", "deck", "skyhawk"),
        (
            (
                "1. Catapult Setup & Launch",
                "Set Flaps HALF, nose-up trim, advance Throttle to 100% MIL, launch off catapult, and raise Landing Gear Handle and Flaps UP.",
                ("Flaps", "Landing Gear Handle - UP", "Throttle"),
                ("ias_mps > 65", "mechanical.gear.value < 0.1"),
            ),
        ),
    ),
    (
        "air_to_ground",
        "A-4E-C",
        "A-4E-C CP-741 / LABS / Shrike Air-to-Ground",
        "Arm Master Arm and Station switches 1-5, choose BOMBS/ROCKETS/LABS/SHRIKE on Function Selector, configure AWRS ripple, and release.",
        ("ground", "ag", "bomb", "rocket", "labs", "shrike", "sead", "cp741"),
        (
            (
                "1. Master Arm, Stations & Function Selector",
                "Enable Master Arm, select active weapon Stations 1-5, set Function Selector (Bombs/Rockets/LABS/Shrike), and execute attack run.",
                ("Master Arm", "Station", "Function"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "weapons_attack",
        "A-4E-C",
        "A-4E-C 20mm Guns & AIM-9 Sidewinder Attack",
        "Arm Master Arm and Guns switch, power optical gunsight, listen for AIM-9 IR tone (no A/A radar), and fire inside visual envelope.",
        ("combat", "guns", "aim9", "sidewinder", "gunsight", "attack", "dogfight"),
        (
            (
                "1. Arm Guns / Sidewinder & Optical Sight",
                "Set Master Arm ON, enable Gun switch or Sidewinder station, acquire visual sight/IR tone, and fire.",
                ("Master Arm", "Gun", "Gunsight"),
                ("flight.payload.gun_rounds",),
            ),
        ),
    ),
    (
        "aar_refuel",
        "A-4E-C",
        "A-4E-C Fixed-Probe Drogue Refueling",
        "Set Flight Refuel / Drop Press switch to FLIGHT REFUEL, match tanker airspeed, and fly fixed right-side probe into drogue basket.",
        ("aar", "refuel", "tanker", "drogue", "probe"),
        (
            (
                "1. Flight Refuel Switch & Basket Contact",
                "Set Drop/Pressurization Refuel switch to FLIGHT REFUEL, call tanker pre-contact, and track basket smoothly.",
                ("Refuel", "TACAN"),
                ("flight.ias_mps",),
            ),
        ),
    ),
    (
        "radar_lock",
        "F-22A",
        "F-22A BVR / ACM Radar Lock & Stealth Bay Override",
        "Select Master Arm ON, BVR (2) or ACM (3/4), enable Radar On/Off, lock bandit with Target Lock, and use Weapon Bay Override if needed.",
        ("radar", "lock", "bvr", "acm", "combat", "enemy", "bandit", "dogfight", "raptor"),
        (
            (
                "1. Master Arm, Radar Mode & Lock",
                "Set Master Arm ON, select (2) BVR or (3)/(4) ACM mode, ensure Radar On, and press Target Lock.",
                ("Master Arm", "(2) Air-to-Air", "Radar On/Off", "Target Lock"),
                ("flight.payload.missiles",),
            ),
        ),
    ),
    (
        "aar_refuel",
        "F-22A",
        "F-22A Boom Air-to-Air Refueling",
        "Open AAR Refueling Port, rendezvous with KC-135 boom tanker on radio, stabilize under boom, and close port after disconnect.",
        ("aar", "refuel", "tanker", "boom", "raptor"),
        (
            (
                "1. Open AAR Port & Take Fuel",
                "Open AAR Port / Refueling Boom door, call tanker ready pre-contact, stabilize, and close port on disconnect.",
                ("AAR", "Refueling"),
                ("flight.ias_mps",),
            ),
        ),
    ),
    (
        "engine_power",
        "F-22A",
        "F-22A Supercruise & Combat Power Management",
        "Use MIL dry (~80%) for Mach 1.5+ fuel-efficient supercruise; full AB (-1.0) for climb/dogfight energy.",
        ("engine", "power", "supercruise", "combat", "cruise", "climb", "raptor"),
        (
            (
                "1. Supercruise MIL vs Full AB",
                "Set Throttle Both to MIL dry for supercruise or MAX AB for combat energy; keep speedbrake stowed.",
                ("Throttle Both", "Airbrake Off"),
                ("engine.RPM.left", "engine.RPM.right"),
            ),
        ),
    ),
    (
        "air_to_ground",
        "F-15C",
        "FC3 Air-to-Ground Modes (A-10A / Su-25 / Su-25T / Flanker / Fulcrum)",
        "Select (7) Air-to-Ground Mode, enable Laser/Shkval/ELINT/IRCM on attack jets (Su-25/T) or CCRP/Maverick on A-10A, designate, and release.",
        ("ground", "ag", "ccip", "ccrp", "bomb", "rocket", "maverick", "shkval", "laser", "sead"),
        (
            (
                "1. A-G Mode & Target Sensor",
                "Select (7) Air-to-Ground Modes; on Su-25/Su-25T enable Laser Designator / Electro-Optical Shkval / ELINT Pod as equipped, designate, and fire.",
                ("(7) Air-to-Ground Modes", "Laser Designator", "Electro-Optical System", "Weapon Fire"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
    (
        "carrier_launch",
        "F-15C",
        "Su-33 Kuznetsov Ski-Jump Launch & Recovery",
        "Unfold wings, engage wheel chocks/brakes, Flaps Down, full Special Afterburner, launch off ski-jump; drop Tail Hook and Autothrust for wire trap.",
        ("carrier", "launch", "kuznetsov", "skijump", "hook", "wing", "su33"),
        (
            (
                "1. Unfold Wings, Special AB & Ski-Jump",
                "Unfold Folding Wings, set Flaps Down, advance to Special Afterburner Mode for heavy launch, and use Tail Hook + Autothrust on recovery.",
                ("Folding Wings", "Special Afterburner", "Tail Hook", "Autothrust"),
                ("ias_mps > 60",),
            ),
        ),
    ),
    (
        "aar_refuel",
        "F-15C",
        "FC3 Air-to-Air Refueling (F-15C / A-10A / Su-33)",
        "Open Refueling Boom/Bay or extend Su-33 probe + ASC Refueling Mode, rendezvous with tanker, and fly smooth formation.",
        ("aar", "refuel", "tanker", "boom", "probe"),
        (
            (
                "1. Refueling Door / Probe & ASC",
                "Toggle Refueling Boom / Bay (and ASC Refueling Mode on Su-33), call tanker pre-contact, and hold steady.",
                ("Refueling", "ASC Refueling"),
                ("flight.ias_mps",),
            ),
        ),
    ),
    (
        "engine_power",
        "F-15C",
        "FC3 Power, Afterburner & Corner-Speed Management",
        "Manage MIL dry for climb/cruise endurance, MAX AB for BFM corner speed (380-450 kt jets, 220-260 kt attack), and Autothrust where equipped.",
        ("engine", "power", "combat", "climb", "cruise", "max continuous", "afterburner"),
        (
            (
                "1. Throttle & Drag Discipline",
                "Retract Airbrake Off, set Throttle Both to MIL/AB as needed for corner speed, and watch fuel/RPM.",
                ("Throttle Both", "Airbrake Off", "Autothrust"),
                ("engine.RPM.left",),
            ),
        ),
    ),
    (
        "emergency_eject",
        "F-15C",
        "FC3 Emergency Fuel Jettison & Ejection",
        "Jettison external fuel tanks/stores if losing thrust or speed; trigger Eject (3 times) if unrecoverable.",
        ("emergency", "eject", "jettison", "bailout"),
        (
            (
                "1. Jettison Tanks or Eject (3x)",
                "Use Jettison Fuel Tanks / Weapons if needed to regain energy, or trigger Eject (3 times) to bail out.",
                ("Jettison", "Eject"),
                ("flight.altitude_agl_m",),
            ),
        ),
    ),
)
