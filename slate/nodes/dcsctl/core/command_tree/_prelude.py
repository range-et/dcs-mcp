# SPDX-License-Identifier: GPL-3.0-or-later
"""Overlapping hierarchical command tree for domain- and flight-phase-based agentic tool discovery."""

CommandBranchId = Literal[
    "takeoff_deck",
    "landing_recovery",
    "navigation_autopilot",
    "bvr_radar",
    "bfm_guns",
    "a2g_weapons",
    "sensors_lighting",
    "countermeasures",
    "comms_radio",
    "emergency_safety",
]

BRANCH_SPECS: dict[CommandBranchId, tuple[str, tuple[str, ...]]] = {
    "takeoff_deck": (
        "Cold start, deck/taxi, catapult launch, flaps, trim, NWS, canopy, and takeoff.",
        (
            "battery", "apu", "jfs", "crank", "engine", "starter", "canopy", "salute",
            "catapult", "launch bar", "wing fold", "nose wheel", "nosewheel", "nws",
            "wheel brake", "parking brake", "taxi", "flap", "trim", "anti-skid",
            "afterburner", "throttle", "hook bypass", "chock", "gear",
        ),
    ),
    "landing_recovery": (
        "Approach, landing gear, flaps, tailhook, speedbrake, DLC, ILS/TACAN, and brakes.",
        (
            "gear", "flap", "hook", "tailhook", "arresting", "speedbrake", "airbrake",
            "spoiler", "dlc", "landing", "approach", "ils", "tacan", "icls",
            "anti-skid", "wheel brake", "parking brake", "nose wheel", "nws", "master arm",
        ),
    ),
    "navigation_autopilot": (
        "Autopilot, steerpoints, waypoints, INS, TACAN, ILS, fuel, and air refueling.",
        (
            "autopilot", "ap ", "attitude", "baro", "radar alt", "steerpoint", "waypoint",
            "nav", "ins", "tacan", "ils", "course", "heading", "hud", "hsi", "ufc",
            "icp", "ded", "fuel", "probe", "refuel", "tanker", "bingo",
        ),
    ),
    "bvr_radar": (
        "Air-to-air master mode, FCR/radar range/azimuth/bars, AACQ/TMS lock, BVR missiles, datalink.",
        (
            "master arm", "master mode", "a/a", "air-to-air", "radar", "fcr", "rf switch",
            "sensor control", "tms", "tdc", "cursor", "lock", "unlock", "undesignate",
            "amraam", "sparrow", "phoenix", "aim-120", "aim-7", "aim-54", "mrm",
            "tws", "rws", "stt", "datalink", "d/l", "link 16", "iff", "hmd", "jhmcs",
            "gun trigger", "weapon select", "missile",
        ),
    ),
    "bfm_guns": (
        "WVR dogfight, ACM/HACQ/PAL/VSL auto-lock, helmet sight, gun, Sidewinder, airbrake.",
        (
            "dogfight", "dgft", "acm", "hacq", "wacq", "vacq", "pal", "vsl", "bore",
            "vertical scan", "sensor control", "tms", "hmd", "jhmcs", "sidewinder",
            "aim-9", "srm", "gun", "cannon", "trigger", "master arm", "speedbrake",
            "airbrake", "cage", "uncage", "undesignate", "break lock", "flare",
        ),
    ),
    "a2g_weapons": (
        "Air-to-ground mode, bombs, HARM/SEAD, Maverick, targeting pod, laser, pickle/release.",
        (
            "a/g", "air-to-ground", "master arm", "bomb", "pickle", "weapon release",
            "store release", "wpn rel", "maverick", "harm", "hts", "sead", "agm",
            "gbu", "jdam", "rocket", "tgp", "tpod", "litening", "atflir", "lantirn",
            "shkval", "laser", "hdpt", "hardpoint", "fuz", "ripple", "ccip", "ccrp",
        ),
    ),
    "sensors_lighting": (
        "HMD/NVG, cockpit/exterior lights, MFD/DDI/TID displays, RWR power, targeting pods.",
        (
            "hmd", "jhmcs", "nvg", "night vision", "light", "formation", "strobe",
            "position", "taxi light", "landing light", "flood", "console", "instrument",
            "ddi", "mfd", "ampcd", "tid", "vdi", "hud", "rwr", "alr", "tgp", "flir",
            "lantirn", "hdpt", "sensor",
        ),
    ),
    "countermeasures": (
        "Chaff, flares, ALE-47/CMDS dispenser programs, RWR, ECM jammer, and defensive systems.",
        (
            "chaff", "flare", "countermeasure", "cms", "cmds", "dispense", "dispenser",
            "ale-", "slap", "jammer", "ecm", "rwr", "alr", "decoy", "program",
        ),
    ),
    "comms_radio": (
        "UHF/VHF radios, intercom, AWACS, ATC, tanker, ground crew, and Jester/RIO calls.",
        (
            "radio", "comm", "uhf", "vhf", "mic", "ptt", "intercom", "ics", "awacs",
            "atc", "tanker", "wingman", "jester", "iceman", "salute", "ground crew",
            "kneeboard", "menu",
        ),
    ),
    "emergency_safety": (
        "Emergency gear/flaps, fire extinguishers, jettison, fuel/engine cutoff, and ejection.",
        (
            "emergency", "eject", "bailout", "jettison", "fire", "extinguish", "cutoff",
            "shutoff", "dump", "master caution", "warning", "reset", "override",
            "paddle", "disengage", "disconnect", "spin", "bleed", "oxygen", "obogs",
        ),
    ),
}

BRANCH_ALIASES: dict[str, CommandBranchId] = {
    "takeoff": "takeoff_deck",
    "deck": "takeoff_deck",
    "carrier": "takeoff_deck",
    "catapult": "takeoff_deck",
    "launch": "takeoff_deck",
    "startup": "takeoff_deck",
    "cold_start": "takeoff_deck",
    "taxi": "takeoff_deck",
    "landing": "landing_recovery",
    "approach": "landing_recovery",
    "recovery": "landing_recovery",
    "case1": "landing_recovery",
    "case_1": "landing_recovery",
    "nav": "navigation_autopilot",
    "navigation": "navigation_autopilot",
    "autopilot": "navigation_autopilot",
    "waypoint": "navigation_autopilot",
    "refuel": "navigation_autopilot",
    "aar": "navigation_autopilot",
    "bvr": "bvr_radar",
    "radar": "bvr_radar",
    "aa": "bvr_radar",
    "a2a": "bvr_radar",
    "lock": "bvr_radar",
    "bfm": "bfm_guns",
    "wvr": "bfm_guns",
    "dogfight": "bfm_guns",
    "guns": "bfm_guns",
    "acm": "bfm_guns",
    "ag": "a2g_weapons",
    "a2g": "a2g_weapons",
    "strike": "a2g_weapons",
    "bombs": "a2g_weapons",
    "sead": "a2g_weapons",
    "sensors": "sensors_lighting",
    "lighting": "sensors_lighting",
    "lights": "sensors_lighting",
    "nvg": "sensors_lighting",
    "displays": "sensors_lighting",
    "cms": "countermeasures",
    "chaff": "countermeasures",
    "flare": "countermeasures",
    "flares": "countermeasures",
    "ecm": "countermeasures",
    "rwr": "countermeasures",
    "comms": "comms_radio",
    "radio": "comms_radio",
    "awacs": "comms_radio",
    "jester": "comms_radio",
    "emergency": "emergency_safety",
    "safety": "emergency_safety",
    "eject": "emergency_safety",
}

PHASE_DEFAULT_BRANCHES: dict[str, tuple[CommandBranchId, ...]] = {
    "cold_parking": ("takeoff_deck", "sensors_lighting", "comms_radio"),
    "taxi_ground": ("takeoff_deck", "sensors_lighting", "comms_radio"),
    "carrier_deck": ("takeoff_deck", "comms_radio", "countermeasures"),
    "takeoff_climb": ("takeoff_deck", "navigation_autopilot", "sensors_lighting"),
    "cruise_nav": ("navigation_autopilot", "bvr_radar", "sensors_lighting"),
    "bvr_combat": ("bvr_radar", "countermeasures", "bfm_guns"),
    "wvr_dogfight": ("bfm_guns", "countermeasures", "bvr_radar"),
    "aar_refuel": ("navigation_autopilot", "sensors_lighting", "comms_radio"),
    "approach_landing": ("landing_recovery", "navigation_autopilot", "comms_radio"),
}
