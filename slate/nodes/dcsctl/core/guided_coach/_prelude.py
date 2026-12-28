# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive step-by-step clickable-cockpit guided coach (box one switch at a time, confirm & advance)."""

COACH_AIRCRAFT_ALIASES: dict[str, str] = {
    "F-14BU": "F-14B",
    "F-14A-135-GR": "F-14B",
    "F-14A-135-GR-Early": "F-14B",
}

PROCEDURE_ALIASES: dict[str, tuple[str, ...]] = {
    "aa_lock": ("aa_lock", "lock", "radar", "radar_lock", "aa", "a_a", "bvr", "dogfight", "weapons", "combat"),
    "carrier_launch": ("carrier_launch", "catapult", "carrier", "launch", "deck", "takeoff", "salute"),
    "case1_landing": ("case1_landing", "case1", "case_1", "landing", "land", "approach", "recovery", "trap"),
    "landing": ("landing", "land", "approach", "recovery", "case1_landing"),
    "takeoff": ("takeoff", "launch", "departure", "carrier_launch"),
}

COACH_PROCEDURES: dict[str, dict[str, tuple[str, tuple[dict[str, str], ...]]]] = {
    "FA-18C_hornet": {
        "aa_lock": (
            "Hornet A/A Radar Lock & Weapons Prep",
            (
                {
                    "title": "Master Mode A/A",
                    "instruction": "Press the A/A Master Mode button (left of HUD) to configure displays for air-to-air.",
                    "control_query": "Master Mode Button - A/A",
                    "bios_field": "MASTER_MODE_AA_LT",
                    "bios_target": "1",
                    "keybind": "1",
                },
                {
                    "title": "Master Arm ARM",
                    "instruction": "Flip the Master Arm switch UP to ARM on the left eyebrow panel.",
                    "control_query": "Master Arm Switch",
                    "bios_field": "MASTER_ARM_SW",
                    "bios_target": "1",
                },
                {
                    "title": "HMD Brightness ON",
                    "instruction": "Turn the HMD OFF/BRT knob clockwise (right of Right DDI) so helmet squares appear.",
                    "control_query": "HMD OFF/BRT Knob",
                    "bios_field": "HMD_OFF_BRT",
                    "bios_target": ">0",
                },
                {
                    "title": "Acquire Target (AACQ / HACQ)",
                    "instruction": "Put the nose on the bandit and bump Sensor Control Switch Right (>10 NM) or Fwd (<10 NM helmet lock) until LOCK lights.",
                    "bios_field": "LS_LOCK",
                    "bios_target": "1",
                    "keybind": "Sensor Control Switch - Right (AACQ) / Fwd (HACQ)",
                },
            ),
        ),
        "carrier_launch": (
            "Hornet Carrier Catapult Launch",
            (
                {
                    "title": "Flaps HALF",
                    "instruction": "Set the FLAP switch to HALF on the left vertical panel.",
                    "control_query": "FLAP Switch",
                    "bios_field": "FLAP_SW",
                    "bios_target": "1",
                },
                {
                    "title": "Dispenser ON",
                    "instruction": "Switch the ALE-47 DISPENSER switch to ON or BYPASS before catapult launch.",
                    "control_query": "DISPENSER Switch",
                    "bios_field": "CMSD_DISPENSE_SW",
                    "bios_target": ">=1",
                },
                {
                    "title": "Run Up Throttle & Salute",
                    "instruction": "Push throttles to MIL/MAX AB (RPM >= 90%) and say 'salute' to launch.",
                    "flight_check": "rpm>=90",
                    "keybind": "Left Shift + U (Salute)",
                },
            ),
        ),
        "case1_landing": (
            "Hornet Approach & Landing Setup",
            (
                {
                    "title": "Landing Gear DOWN",
                    "instruction": "Slow below 250 kt and pull the Landing Gear Control Handle DOWN.",
                    "control_query": "Landing Gear Control Handle",
                    "flight_check": "gear_down",
                    "keybind": "G",
                },
                {
                    "title": "Flaps FULL",
                    "instruction": "Set the FLAP switch to FULL on the left vertical panel.",
                    "control_query": "FLAP Switch",
                    "bios_field": "FLAP_SW",
                    "bios_target": "0",
                },
                {
                    "title": "Master Arm SAFE",
                    "instruction": "Flip the Master Arm switch DOWN to SAFE before touchdown.",
                    "control_query": "Master Arm Switch",
                    "bios_field": "MASTER_ARM_SW",
                    "bios_target": "0",
                },
            ),
        ),
    },
    "F-16C_50": {
        "aa_lock": (
            "Viper A/A FCR Lock Setup",
            (
                {
                    "title": "FCR Power FCR",
                    "instruction": "Flip the FCR power switch UP to FCR on the right console Sensor Power panel.",
                    "control_query": "FCR Switch",
                    "bios_field": "FCR_PWR_SW",
                    "bios_target": "1",
                },
                {
                    "title": "RF Switch NORM",
                    "instruction": "Confirm the RF switch is UP in NORM on the left aux panel so the radar can emit.",
                    "control_query": "RF Switch",
                    "bios_field": "RF_SW",
                    "bios_target": "2",
                },
                {
                    "title": "Master Arm ARM",
                    "instruction": "Flip the MASTER ARM switch UP to ARM on the left eyebrow panel.",
                    "control_query": "MASTER ARM Switch",
                    "bios_field": "MASTER_ARM_SW",
                    "bios_target": "2",
                },
                {
                    "title": "Lock Bandit (TMS Right / Up)",
                    "instruction": "Press TMS Right (30x20 HUD scan in DGFT) or TMS Up (Bore / STT) to lock the bandit.",
                    "keybind": "TMS Right (30x20 ACM) / TMS Up (STT/Bore)",
                },
            ),
        ),
        "landing": (
            "Viper Approach & Landing Setup",
            (
                {
                    "title": "Landing Gear DOWN",
                    "instruction": "Slow below 250 kt and move the LG Handle DOWN.",
                    "control_query": "LG Handle",
                    "flight_check": "gear_down",
                    "keybind": "G",
                },
                {
                    "title": "Master Arm OFF",
                    "instruction": "Flip the MASTER ARM switch to OFF/SAFE for landing.",
                    "control_query": "MASTER ARM Switch",
                    "bios_field": "MASTER_ARM_SW",
                    "bios_target": "1",
                },
            ),
        ),
    },
    "F-14B": {
        "carrier_launch": (
            "Tomcat Carrier Launch",
            (
                {
                    "title": "Flaps DOWN",
                    "instruction": "Pull the Flap Lever DOWN on the left console.",
                    "control_query": "Flap Lever",
                    "flight_check": "flaps_down",
                },
                {
                    "title": "Run Up & Salute",
                    "instruction": "Advance throttles to MIL/AB (RPM >= 90%) and say 'salute' to launch.",
                    "flight_check": "rpm>=90",
                    "keybind": "Left Shift + U (Salute)",
                },
            ),
        ),
        "aa_lock": (
            "Tomcat A/A Weapons & PAL Setup",
            (
                {
                    "title": "Master Arm ON",
                    "instruction": "Lift the Master Arm cover and flip Master Arm ON on the left vertical panel.",
                    "control_query": "Master Arm",
                },
                {
                    "title": "HUD Display Mode A/A",
                    "instruction": "Press the A/A Display Mode button on the center panel.",
                    "control_query": "HUD Mode A/A",
                },
                {
                    "title": "Acquire Target (PAL / VSL)",
                    "instruction": "Select PAL (<15 NM forward auto-lock) on the stick or ask Joker for Jester STT lock.",
                    "keybind": "PAL / VSL / Jester STT",
                },
            ),
        ),
    },
}
