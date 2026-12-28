# SPDX-License-Identifier: GPL-3.0-or-later
"""Unified executable cockpit checklists (coach click-to-proceed + auto do-it-for-me) across all aircraft & sims."""

COACH_AIRCRAFT_ALIASES: dict[str, str] = {
    "F-14BU": "F-14B",
    "F-14A-135-GR": "F-14B",
    "F-14A-135-GR-Early": "F-14B",
    "Su-27": "F-15C",
    "Su-33": "F-15C",
    "J-11A": "F-15C",
    "MiG-29A": "F-15C",
    "MiG-29S": "F-15C",
    "MiG-29G": "F-15C",
    "A-10A": "FC3_ATTACK",
    "Su-25": "FC3_ATTACK",
    "Su-25T": "FC3_ATTACK",
    "P-51D-30-NA": "P-51D",
    "TF-51D": "P-51D",
    "F-5E-3_FC": "F-5E-3_FC",
    "F-86F_FC": "FC2024_GUN",
    "MiG-15bis_FC": "FC2024_GUN",
    "BMS_F16": "BMS_F16",
    "BMS_F15C": "BMS_F16",
    "BMS_FA18C": "BMS_F16",
    "bms:F-16C_50": "BMS_F16",
    "NUCLEAR_OPTION": "NUCLEAR_OPTION",
}

PROCEDURE_ALIASES: dict[str, tuple[str, ...]] = {
    "lock_next_target": (
        "lock_next_target", "lock_next", "next_target", "next_bandit", "cycle_target",
        "switch_target", "next_contact", "step_target", "tws_next", "multiple_bandits",
    ),
    "aa_lock": (
        "aa_lock", "radar_acquire", "radar_acquire_tws", "tws", "radar_lock",
        "lock", "radar", "scan", "slew", "bvr", "aa", "a_a",
    ),
    "bfm_dogfight": ("bfm_dogfight", "dogfight", "bfm", "wvr", "acm", "guns", "furball"),
    "cold_start": ("cold_start", "cold", "startup", "start_up", "ramp"),
    "carrier_launch": ("carrier_launch", "catapult", "carrier", "launch", "deck", "salute"),
    "takeoff": ("takeoff", "take_off", "departure", "runway"),
    "case1_landing": ("case1_landing", "case1", "case_1", "trap", "carrier_landing", "landing", "land", "approach", "recovery"),
    "landing": ("landing", "land", "approach", "recovery", "case1_landing"),
    "a2g_strike": ("a2g_strike", "a2g", "ag", "a_g", "strike", "bomb", "tgp", "lantirn", "sead", "ground"),
    "defensive_cms": ("defensive_cms", "cms", "countermeasures", "chaff", "flare", "flares", "defensive"),
}

_StepSpec = dict[str, str]
_ProcSpec = tuple[str, str, tuple[_StepSpec, ...]]

COACH_PROCEDURES: dict[str, dict[str, _ProcSpec]] = {
    "FA-18C_hornet": {
        "cold_start": (
            "Hornet Cold Start",
            "rpm>=60",
            (
                {"title": "Battery ON", "instruction": "Set Battery Switch to ON (right console).", "control_query": "Battery Switch", "command_query": "Battery Switch - ON", "bios_field": "BATTERY_SW", "bios_target": "2"},
                {"title": "APU ON", "instruction": "Flip APU Switch ON and wait for green READY light.", "control_query": "APU Control Switch", "command_query": "APU Control Switch, ON/OFF", "bios_field": "APU_CONTROL_SW", "bios_target": "1"},
                {"title": "Crank Right Engine", "instruction": "Flip Engine Crank Switch RIGHT and advance right throttle to IDLE at 25% RPM.", "control_query": "Engine Crank Switch", "command_query": "Engine Crank Switch - RIGHT", "optional": "1"},
                {"title": "Crank Left Engine", "instruction": "Flip Engine Crank Switch LEFT and advance left throttle to IDLE.", "control_query": "Engine Crank Switch", "command_query": "Engine Crank Switch - LEFT", "flight_check": "rpm>=60", "optional": "1"},
                {"title": "Flaps HALF & Close Canopy", "instruction": "Set FLAP Switch to HALF and close the canopy.", "control_query": "FLAP Switch", "command_query": "FLAP Switch - HALF", "bios_field": "FLAP_SW", "bios_target": "1"},
            ),
        ),
        "carrier_launch": (
            "Hornet Carrier Catapult Launch",
            "airborne",
            (
                {"title": "Flaps HALF", "instruction": "Set the FLAP switch to HALF on the left vertical panel.", "control_query": "FLAP Switch", "command_query": "FLAP Switch - HALF", "bios_field": "FLAP_SW", "bios_target": "1"},
                {"title": "Dispenser ON", "instruction": "Switch ALE-47 DISPENSER to ON or BYPASS before launch.", "control_query": "DISPENSER Switch", "command_query": "DISPENSER Switch - ON", "bios_field": "CMSD_DISPENSE_SW", "bios_target": ">=1"},
                {"title": "Spread Wings", "instruction": "Confirm Wing Fold Handle is SPREAD and locked.", "control_query": "Wing Fold Control Handle", "command_query": "Wing Fold Control Handle - SPREAD", "optional": "1"},
                {"title": "Run Up Throttle & Salute", "instruction": "Push throttles to MIL/MAX AB (RPM >= 90%) and command Pilot Salute.", "command_query": "Pilot Salute", "flight_check": "rpm>=90", "keybind": "Left Shift + U (Salute)"},
            ),
        ),
        "takeoff": (
            "Hornet Shore Takeoff & Clean Up",
            "airborne",
            (
                {"title": "Flaps HALF", "instruction": "Set FLAP Switch to HALF before brake release.", "control_query": "FLAP Switch", "command_query": "FLAP Switch - HALF", "bios_field": "FLAP_SW", "bios_target": "1"},
                {"title": "Gear UP", "instruction": "On positive climb raise Landing Gear Handle UP (<240 kt).", "control_query": "Landing Gear Control Handle", "command_query": "Landing Gear Control Handle - UP", "flight_check": "gear_up", "keybind": "G"},
                {"title": "Flaps AUTO", "instruction": "Set FLAP Switch UP to AUTO for climbout.", "control_query": "FLAP Switch", "command_query": "FLAP Switch - AUTO", "bios_field": "FLAP_SW", "bios_target": "2"},
            ),
        ),
        "aa_lock": (
            "Hornet Active A/A Radar Search, Slew & Lock",
            "radar_lock",
            (
                {"title": "Master Mode A/A", "instruction": "Press the A/A Master Mode button (left of HUD).", "control_query": "Master Mode Button - A/A", "command_query": "Master Mode Button - A/A", "bios_field": "MASTER_MODE_AA_LT", "bios_target": "1", "keybind": "1"},
                {"title": "Master Arm ARM", "instruction": "Flip Master Arm UP to ARM (left eyebrow panel).", "control_query": "Master Arm Switch", "command_query": "Master Arm Switch - ARM", "bios_field": "MASTER_ARM_SW", "bios_target": "1"},
                {"title": "HMD Brightness ON", "instruction": "Rotate HMD OFF/BRT clockwise for helmet symbology.", "control_query": "HMD OFF/BRT Knob", "command_query": "HMD OFF/BRT Knob", "command_value": "45000", "bios_field": "HMD_OFF_BRT", "bios_target": ">0", "optional": "1"},
                {"title": "Slew Radar Antenna Elevation", "instruction": "Slew radar antenna elevation toward bandit altitude band.", "command_query": "Radar Elevation Control", "command_value": "auto_elev", "optional": "1"},
                {"title": "Right DDI SOI & AACQ Lock", "instruction": "Bump Sensor Control Switch Right to make RDR ATTK SOI and trigger AACQ lock.", "command_query": "Sensor Control Switch - Right", "repeat_count": "2", "bios_field": "LS_LOCK", "bios_target": "1", "keybind": "Sensor Control Switch - Right"},
            ),
        ),
        "lock_next_target": (
            "Hornet TWS Multi-Track & Lock Next Target",
            "radar_lock",
            (
                {"title": "Master Mode A/A", "instruction": "Ensure A/A Master Mode is active.", "control_query": "Master Mode Button - A/A", "command_query": "Master Mode Button - A/A", "bios_field": "MASTER_MODE_AA_LT", "bios_target": "1"},
                {"title": "Slew Radar Elevation to Next Bandit", "instruction": "Slew radar elevation onto the next bandit's altitude.", "command_query": "Radar Elevation Control", "command_value": "auto_elev", "optional": "1"},
                {"title": "Cycle L&S / Step Next Trackfile", "instruction": "Press Undesignate to step L&S to the next TWS trackfile (or clear old STT).", "command_query": "Undesignate/Nose Wheel Steer Switch", "keybind": "S (Undesignate/NWS)"},
                {"title": "Acquire Next Bandit (AACQ)", "instruction": "Bump Sensor Control Switch Right to lock the stepped bandit.", "command_query": "Sensor Control Switch - Right", "bios_field": "LS_LOCK", "bios_target": "1", "keybind": "Sensor Control Switch - Right"},
            ),
        ),
        "bfm_dogfight": (
            "Hornet WVR Dogfight & Helmet HACQ",
            "radar_lock",
            (
                {"title": "Master Mode A/A", "instruction": "Press A/A Master Mode.", "control_query": "Master Mode Button - A/A", "command_query": "Master Mode Button - A/A", "bios_field": "MASTER_MODE_AA_LT", "bios_target": "1"},
                {"title": "Master Arm ARM", "instruction": "Set Master Arm to ARM.", "control_query": "Master Arm Switch", "command_query": "Master Arm Switch - ARM", "bios_field": "MASTER_ARM_SW", "bios_target": "1"},
                {"title": "Select Sidewinder", "instruction": "Select AIM-9 Sidewinder (or Gun) on Weapon Select.", "command_query": "Select Sidewinder", "optional": "1"},
                {"title": "Helmet HACQ Auto-Lock", "instruction": "Press Sensor Control Switch Fwd for HACQ helmet circle lock.", "command_query": "Sensor Control Switch - Fwd", "bios_field": "LS_LOCK", "bios_target": "1", "keybind": "Sensor Control Switch - Fwd"},
            ),
        ),
        "a2g_strike": (
            "Hornet Air-to-Ground Strike Setup",
            "MASTER_MODE_AG_LT==1",
            (
                {"title": "Master Mode A/G", "instruction": "Press the A/G Master Mode button (left of HUD).", "control_query": "Master Mode Button - A/G", "command_query": "Master Mode Button - A/G", "bios_field": "MASTER_MODE_AG_LT", "bios_target": "1", "keybind": "2"},
                {"title": "Master Arm ARM", "instruction": "Flip Master Arm UP to ARM.", "control_query": "Master Arm Switch", "command_query": "Master Arm Switch - ARM", "bios_field": "MASTER_ARM_SW", "bios_target": "1"},
                {"title": "Dispenser ON", "instruction": "Ensure ALE-47 Dispenser is ON for SAM defense.", "control_query": "DISPENSER Switch", "command_query": "DISPENSER Switch - ON", "bios_field": "CMSD_DISPENSE_SW", "bios_target": ">=1", "optional": "1"},
            ),
        ),
        "case1_landing": (
            "Hornet Approach & Case I Landing Setup",
            "gear_down",
            (
                {"title": "Slow Below 250 kt", "instruction": "Extend Speedbrake to decelerate below 250 kt.", "command_query": "Speed Brake Switch - EXTEND", "flight_check": "speed<250", "optional": "1"},
                {"title": "Tailhook DOWN", "instruction": "Drop Arresting Hook for carrier trap (skip ashore).", "control_query": "Arresting Hook Handle", "command_query": "Arresting Hook Handle - Cycle", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Pull Landing Gear Control Handle DOWN.", "control_query": "Landing Gear Control Handle", "command_query": "Landing Gear Control Handle - DOWN", "flight_check": "gear_down", "keybind": "G"},
                {"title": "Flaps FULL", "instruction": "Set FLAP Switch to FULL.", "control_query": "FLAP Switch", "command_query": "FLAP Switch - FULL", "bios_field": "FLAP_SW", "bios_target": "0"},
                {"title": "Master Arm SAFE", "instruction": "Flip Master Arm DOWN to SAFE before touchdown.", "control_query": "Master Arm Switch", "command_query": "Master Arm Switch - SAFE", "bios_field": "MASTER_ARM_SW", "bios_target": "0"},
            ),
        ),
        "defensive_cms": (
            "Hornet Defensive Countermeasures",
            "cms_on",
            (
                {"title": "Dispenser ON", "instruction": "Switch ALE-47 DISPENSER to ON.", "control_query": "DISPENSER Switch", "command_query": "DISPENSER Switch - ON", "bios_field": "CMSD_DISPENSE_SW", "bios_target": ">=1"},
                {"title": "Dispense Chaff/Flares", "instruction": "Bump Dispense Switch Aft (flares) or Forward (chaff).", "command_query": "Dispense Switch - Aft", "optional": "1"},
            ),
        ),
    },
    "F-16C_50": {
        "cold_start": (
            "Viper Cold Start",
            "rpm>=60",
            (
                {"title": "Main Power MAIN PWR", "instruction": "Move MAIN PWR Switch to MAIN PWR.", "control_query": "MAIN PWR Switch", "command_query": "MAIN PWR Switch - MAIN PWR", "bios_field": "MAIN_PWR_SW", "bios_target": "2"},
                {"title": "JFS Start 2", "instruction": "Engage JFS Switch START 2 and move throttle to IDLE at 20% RPM.", "control_query": "JFS Switch", "command_query": "JFS Switch - START 2", "flight_check": "rpm>=60", "optional": "1"},
                {"title": "Avionics & FCR Power", "instruction": "Turn MMC, MFD, UFC, and FCR power switches ON.", "control_query": "FCR Switch", "command_query": "FCR Switch - FCR", "bios_field": "FCR_PWR_SW", "bios_target": "1"},
                {"title": "Close Canopy", "instruction": "Close and lock the Canopy Handle.", "control_query": "Canopy Handle", "command_query": "Canopy Handle", "optional": "1"},
            ),
        ),
        "takeoff": (
            "Viper Takeoff & Clean Up",
            "airborne",
            (
                {"title": "Master Arm OFF", "instruction": "Verify Master Arm OFF for takeoff.", "control_query": "MASTER ARM Switch", "command_query": "MASTER ARM Switch - OFF", "bios_field": "MASTER_ARM_SW", "bios_target": "1", "optional": "1"},
                {"title": "Gear UP", "instruction": "Raise LG Handle UP on positive climb (<250 kt).", "control_query": "LG Handle", "command_query": "LG Handle - UP", "flight_check": "gear_up", "keybind": "G"},
            ),
        ),
        "aa_lock": (
            "Viper Active FCR Search, Elevation Slew & Lock",
            "radar_lock",
            (
                {"title": "FCR Power FCR", "instruction": "Flip FCR power switch UP to FCR (right console).", "control_query": "FCR Switch", "command_query": "FCR Switch - FCR", "bios_field": "FCR_PWR_SW", "bios_target": "1"},
                {"title": "RF Switch NORM", "instruction": "Confirm RF Switch is UP in NORM (left aux panel).", "control_query": "RF Switch", "command_query": "RF Switch - NORM", "bios_field": "RF_SW", "bios_target": "2"},
                {"title": "ICP Master Mode A-A", "instruction": "Press ICP A-A Master Mode button.", "control_query": "ICP Master Mode Button - A-A", "command_query": "ICP Master Mode Button - A-A"},
                {"title": "Master Arm ARM", "instruction": "Flip MASTER ARM switch UP to ARM.", "control_query": "MASTER ARM Switch", "command_query": "MASTER ARM Switch - MASTER ARM", "bios_field": "MASTER_ARM_SW", "bios_target": "2"},
                {"title": "Bug & Lock Target (TMS Right / Up)", "instruction": "Press TMS Right (TWS/ACM 30x20) then TMS Up (STT/Bore).", "command_query": "Target Management Switch - Right", "keybind": "TMS Right / TMS Up"},
            ),
        ),
        "lock_next_target": (
            "Viper TWS Multi-Target Step (Lock Next Target)",
            "radar_lock",
            (
                {"title": "Verify FCR & RF Emit", "instruction": "Ensure FCR Switch FCR and RF Switch NORM.", "control_query": "FCR Switch", "command_query": "FCR Switch - FCR", "bios_field": "FCR_PWR_SW", "bios_target": "1"},
                {"title": "ICP A-A Mode", "instruction": "Ensure ICP A-A Master Mode is selected.", "control_query": "ICP Master Mode Button - A-A", "command_query": "ICP Master Mode Button - A-A"},
                {"title": "Step Next TWS Track (TMS Right)", "instruction": "Press TMS Right to cycle bugged track to the next TWS bandit.", "command_query": "Target Management Switch - Right", "keybind": "TMS Right"},
                {"title": "Lock Track (TMS Up)", "instruction": "Press TMS Up to promote bugged target to STT if needed.", "command_query": "Target Management Switch - Up", "keybind": "TMS Up"},
            ),
        ),
        "bfm_dogfight": (
            "Viper Dogfight Override & ACM 30x20 (Clears NO RAD)",
            "radar_lock",
            (
                {"title": "Dogfight Override", "instruction": "Select DOGFIGHT Override on throttle.", "command_query": "DOGFIGHT/Missile Override Switch - DOGFIGHT"},
                {"title": "Clear NO RAD (TMS Right 30x20)", "instruction": "Press TMS Right to activate ACM 30x20 HUD scan.", "command_query": "Target Management Switch - Right", "keybind": "TMS Right"},
                {"title": "Master Arm ARM", "instruction": "Set Master Arm UP to ARM.", "control_query": "MASTER ARM Switch", "command_query": "MASTER ARM Switch - MASTER ARM", "bios_field": "MASTER_ARM_SW", "bios_target": "2"},
            ),
        ),
        "a2g_strike": (
            "Viper A-G TGP & Weapons Setup",
            "MASTER_ARM_SW==2",
            (
                {"title": "ICP A-G Mode", "instruction": "Press ICP A-G Master Mode.", "control_query": "ICP Master Mode Button - A-G", "command_query": "ICP Master Mode Button - A-G"},
                {"title": "Right HDPT (TGP) ON", "instruction": "Flip RIGHT HDPT Switch ON for Litening/Sniper TGP.", "control_query": "RIGHT HDPT Switch", "command_query": "RIGHT HDPT Switch - ON", "optional": "1"},
                {"title": "Master Arm ARM", "instruction": "Flip MASTER ARM Switch to ARM.", "control_query": "MASTER ARM Switch", "command_query": "MASTER ARM Switch - MASTER ARM", "bios_field": "MASTER_ARM_SW", "bios_target": "2"},
            ),
        ),
        "landing": (
            "Viper Approach & Landing Setup",
            "gear_down",
            (
                {"title": "Extend Speedbrake (<250 kt)", "instruction": "Slow below 250 kt with speedbrake.", "command_query": "SPD BRK Switch - Aft/EXTEND", "flight_check": "speed<250", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Move LG Handle DOWN.", "control_query": "LG Handle", "command_query": "LG Handle - DN", "flight_check": "gear_down", "keybind": "G"},
                {"title": "Master Arm OFF", "instruction": "Flip MASTER ARM Switch to OFF/SAFE.", "control_query": "MASTER ARM Switch", "command_query": "MASTER ARM Switch - OFF", "bios_field": "MASTER_ARM_SW", "bios_target": "1"},
            ),
        ),
        "defensive_cms": (
            "Viper Countermeasures Dispense",
            "cms_on",
            (
                {"title": "CMS Fwd Program 1", "instruction": "Press CMS Forward to run defensive chaff/flare program.", "command_query": "Countermeasures Management Switch - Fwd"},
            ),
        ),
    },
    "F-14B": {
        "cold_start": (
            "Tomcat Cold Start",
            "rpm>=60",
            (
                {"title": "Parking Brake & Oxygen", "instruction": "Set Parking Brake and PILOT Oxygen ON.", "control_query": "PILOT Oxygen On", "command_query": "PILOT Oxygen On", "optional": "1"},
                {"title": "Engine Start", "instruction": "Crank right then left engine (or run Auto Start).", "command_query": "Auto Start", "flight_check": "rpm>=60", "optional": "1"},
            ),
        ),
        "carrier_launch": (
            "Tomcat Carrier Catapult Launch",
            "airborne",
            (
                {"title": "Wing Sweep AUTO", "instruction": "Set Wing Sweep AUTO and press Master Reset.", "command_query": "TOGGLE PILOT Wing Sweep Auto Mode", "optional": "1"},
                {"title": "Flaps DOWN", "instruction": "Pull Flap Lever DOWN on left console.", "control_query": "Flap Lever", "command_query": "Flaps Down", "flight_check": "flaps_down"},
                {"title": "Nose Strut Kneel", "instruction": "Command Nose Strut Kneel for shuttle hookup.", "control_query": "Nose Strut", "command_query": "Nose strut kneel", "optional": "1"},
                {"title": "Run Up & Salute", "instruction": "Run throttles to MIL/AB (RPM >= 90%) and Catapult Salute.", "command_query": "Catapult Salute", "flight_check": "rpm>=90", "keybind": "Left Shift + U"},
            ),
        ),
        "takeoff": (
            "Tomcat Shore Takeoff",
            "airborne",
            (
                {"title": "Flaps DOWN", "instruction": "Lower Flaps Down for takeoff.", "control_query": "Flap Lever", "command_query": "Flaps Down", "flight_check": "flaps_down"},
                {"title": "Gear & Flaps UP", "instruction": "Raise Gears Up and Flaps Up after positive climb.", "command_query": "Gears Up", "flight_check": "gear_up"},
            ),
        ),
        "aa_lock": (
            "Tomcat A/A Weapons, Jester TWS & PAL Lock",
            "radar_lock",
            (
                {"title": "Master Arm ON", "instruction": "Open Master Arm cover and set Master Arm ON.", "control_query": "Master Arm", "command_query": "Master arm on and cover open", "bios_field": "PLT_MASTER_ARM_SW", "bios_target": "1"},
                {"title": "HUD Display Mode A/A", "instruction": "Select A/A Display Mode on center panel.", "control_query": "HUD Mode A/A", "command_query": "Display mode air to air", "optional": "1"},
                {"title": "Jester Radar TWS / Range", "instruction": "Set Jester WCS ON and TID range 100 NM for multi-bandit TWS.", "command_query": "jester:wcs_on", "optional": "1"},
                {"title": "Acquire Target (PAL / Jester STT)", "instruction": "Use PAL (<15 NM forward auto-lock) or Jester STT lock.", "command_query": "Target designate fwd / PAL", "keybind": "PAL / VSL / Jester STT"},
            ),
        ),
        "lock_next_target": (
            "Tomcat Drop & Lock Next Bandit (Jester / PAL)",
            "radar_lock",
            (
                {"title": "Drop Current Track", "instruction": "Command Jester Break Lock to release previous track.", "command_query": "jester:break_lock", "optional": "1"},
                {"title": "Acquire Next Bandit (PAL / STT)", "instruction": "Engage PAL forward scan or Jester STT lock on next bandit.", "command_query": "Target designate fwd / PAL", "keybind": "PAL / Jester STT"},
            ),
        ),
        "bfm_dogfight": (
            "Tomcat WVR Dogfight (VSL / PLM)",
            "radar_lock",
            (
                {"title": "Master Arm ON", "instruction": "Set Master Arm ON.", "control_query": "Master Arm", "command_query": "Master arm on and cover open", "bios_field": "PLT_MASTER_ARM_SW", "bios_target": "1"},
                {"title": "Select Sidewinder / Gun", "instruction": "Select Sidewinder or Gun on stick weapon selector.", "command_query": "Weapon Selector Sidewinder Missiles", "optional": "1"},
                {"title": "PAL / VSL Auto-Lock", "instruction": "Trigger PAL / VSL vertical scan auto-lock.", "command_query": "Target designate fwd / PAL"},
            ),
        ),
        "a2g_strike": (
            "Tomcat A/G LANTIRN Setup",
            "PLT_MASTER_ARM_SW==1",
            (
                {"title": "Master Arm ON", "instruction": "Set Master Arm ON.", "control_query": "Master Arm", "command_query": "Master arm on and cover open", "bios_field": "PLT_MASTER_ARM_SW", "bios_target": "1"},
                {"title": "Jester A/G & LANTIRN", "instruction": "Switch Jester to A/G ordnance mode.", "command_query": "jester:a2g", "optional": "1"},
            ),
        ),
        "case1_landing": (
            "Tomcat Case I / Airfield Recovery",
            "gear_down",
            (
                {"title": "Tailhook DOWN", "instruction": "Lower Hook Lever for carrier trap.", "control_query": "PILOT Hook Lever", "command_query": "PILOT Hook Lever", "bios_field": "PLT_HOOK_LEVER", "bios_target": "1", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Slow <250 kt and lower Gears Down.", "control_query": "PILOT Landing Gear Lever", "command_query": "Gears Down", "flight_check": "gear_down"},
                {"title": "Flaps DOWN", "instruction": "Lower Flaps Down (<225 kt).", "control_query": "Flap Lever", "command_query": "Flaps Down", "flight_check": "flaps_down"},
            ),
        ),
    },
    "F-15C": {
        "cold_start": (
            "FC3 / F-15C Cold Start",
            "rpm>=60",
            (
                {"title": "Electric Power ON", "instruction": "Switch Electric Power ON.", "command_query": "Electric Power Switch"},
                {"title": "Close Canopy", "instruction": "Close the canopy.", "command_query": "Canopy Open/Close", "optional": "1"},
                {"title": "Start Engines", "instruction": "Command Engines Start and wait for RPM > 60%.", "command_query": "Engines Start", "flight_check": "rpm>=60"},
            ),
        ),
        "takeoff": (
            "FC3 / F-15C Takeoff & Clean Up",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Retract Landing Gear Up on positive climb.", "command_query": "Landing Gear Up", "flight_check": "gear_up"},
                {"title": "Flaps UP", "instruction": "Retract Flaps Up.", "command_query": "Flaps Up", "flight_check": "flaps_up", "optional": "1"},
            ),
        ),
        "aa_lock": (
            "FC3 / F-15C Active BVR TWS Search, Slew & Lock",
            "radar_lock",
            (
                {"title": "BVR Air-to-Air Mode", "instruction": "Select (2) Air-to-Air Beyond Visual Range Modes.", "command_query": "(2) Air-to-Air Beyond Visual Range Modes"},
                {"title": "Radar Emit ON", "instruction": "Toggle Radar On.", "command_query": "Radar On/Off"},
                {"title": "Select TWS Multi-Track", "instruction": "Toggle Radar RWS/TWS Mode Select for multi-bandit tracking.", "command_query": "Radar RWS/TWS Mode Select", "optional": "1"},
                {"title": "Slew Scan Zone Elevation", "instruction": "Slew radar scan zone up/down toward bandit altitude.", "command_query": "Scan Zone", "command_value": "auto_elev", "optional": "1"},
                {"title": "Lock Target", "instruction": "Command Target Lock on designated contact.", "command_query": "Target Lock"},
            ),
        ),
        "lock_next_target": (
            "FC3 / F-15C Break & Lock Next Target",
            "radar_lock",
            (
                {"title": "Return To Search / Unlock", "instruction": "Drop current lock to step to next bandit.", "command_query": "Return To Search", "optional": "1"},
                {"title": "Slew Scan Zone Elevation", "instruction": "Slew scan elevation onto the next bandit's altitude.", "command_query": "Scan Zone", "command_value": "auto_elev", "optional": "1"},
                {"title": "Lock Next Target", "instruction": "Command Target Lock on the next contact.", "command_query": "Target Lock"},
            ),
        ),
        "bfm_dogfight": (
            "FC3 / F-15C WVR Dogfight Vertical Scan",
            "radar_lock",
            (
                {"title": "ACM Vertical Scan Mode", "instruction": "Select (3) Close Air Combat Vertical Scan Mode.", "command_query": "(3) Close Air Combat Vertical Scan Mode"},
                {"title": "Select Gun / IR Missile", "instruction": "Select Cannon or Weapon Change.", "command_query": "Cannon", "optional": "1"},
            ),
        ),
        "landing": (
            "FC3 / F-15C Approach & Landing Setup",
            "gear_down",
            (
                {"title": "Navigation Mode", "instruction": "Select (1) Navigation Modes.", "command_query": "(1) Navigation Modes"},
                {"title": "Airbrake ON (<250 kt)", "instruction": "Deploy Airbrake On to decelerate.", "command_query": "Airbrake On", "flight_check": "speed<250", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Extend Landing Gear Down.", "command_query": "Landing Gear Down", "flight_check": "gear_down"},
                {"title": "Landing Flaps", "instruction": "Extend Flaps Landing Position.", "command_query": "Flaps Landing Position", "flight_check": "flaps_down", "optional": "1"},
            ),
        ),
        "a2g_strike": (
            "FC3 Air-to-Ground Strike Setup",
            "airborne",
            (
                {"title": "Air-to-Ground Mode", "instruction": "Select (7) Air-to-Ground Modes.", "command_query": "(7) Air-to-Ground Modes", "optional": "1"},
                {"title": "Electro-Optical / Shkval ON", "instruction": "Activate Electro-Optical System (Shkval/TV) if equipped.", "command_query": "Electro-Optical System On/Off", "optional": "1"},
                {"title": "Laser Ranger / Designator ON", "instruction": "Activate Laser Ranger On/Off for CCIP/guided release.", "command_query": "Laser Ranger On/Off", "optional": "1"},
                {"title": "Lock Ground Target", "instruction": "Command Target Lock on designated ground target.", "command_query": "Target Lock", "optional": "1"},
            ),
        ),
        "defensive_cms": (
            "FC3 Countermeasures Dispense",
            "cms_on",
            (
                {"title": "Dispense Flares", "instruction": "Release IR flares.", "command_query": "Countermeasures Flares Dispense", "optional": "1"},
                {"title": "Dispense Chaff", "instruction": "Release radar chaff.", "command_query": "Countermeasures Chaff Dispense", "optional": "1"},
            ),
        ),
    },
    "FC3_ATTACK": {
        "cold_start": (
            "Attacker Cold Start",
            "rpm>=60",
            (
                {"title": "Electric Power ON", "instruction": "Switch Electric Power ON.", "command_query": "Electric Power Switch"},
                {"title": "Close Canopy", "instruction": "Close the canopy.", "command_query": "Canopy Open/Close", "optional": "1"},
                {"title": "Start Engines", "instruction": "Command Engines Start and wait for RPM > 60%.", "command_query": "Engines Start", "flight_check": "rpm>=60"},
            ),
        ),
        "takeoff": (
            "Attacker Takeoff & Clean Up",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Retract Landing Gear Up on positive climb.", "command_query": "Landing Gear Up", "flight_check": "gear_up"},
                {"title": "Flaps UP", "instruction": "Retract Flaps Up.", "command_query": "Flaps Up", "flight_check": "flaps_up", "optional": "1"},
            ),
        ),
        "a2g_strike": (
            "Attacker Air-to-Ground Strike Setup",
            "airborne",
            (
                {"title": "Air-to-Ground Mode", "instruction": "Select (7) Air-to-Ground Modes.", "command_query": "(7) Air-to-Ground Modes"},
                {"title": "Electro-Optical / Shkval ON", "instruction": "Activate Electro-Optical System (Shkval/TV) if equipped.", "command_query": "Electro-Optical System On/Off", "optional": "1"},
                {"title": "Laser Ranger / Designator ON", "instruction": "Activate Laser Ranger/Designator if equipped.", "command_query": "Laser Ranger On/Off", "optional": "1"},
                {"title": "Lock Ground Target", "instruction": "Command Target Lock on designated ground target.", "command_query": "Target Lock", "optional": "1"},
            ),
        ),
        "bfm_dogfight": (
            "Attacker Visual Guns / IR Self-Defense",
            "airborne",
            (
                {"title": "Select Cannon", "instruction": "Select Cannon for visual/guns defense (no A/A radar).", "command_query": "Cannon"},
            ),
        ),
        "landing": (
            "Attacker Approach & Landing Setup",
            "gear_down",
            (
                {"title": "Navigation Mode", "instruction": "Select (1) Navigation Modes.", "command_query": "(1) Navigation Modes", "optional": "1"},
                {"title": "Airbrake ON (<250 kt)", "instruction": "Deploy Airbrake On to decelerate.", "command_query": "Airbrake On", "flight_check": "speed<250", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Extend Landing Gear Down.", "command_query": "Landing Gear Down", "flight_check": "gear_down"},
                {"title": "Landing Flaps", "instruction": "Extend Flaps Landing Position.", "command_query": "Flaps Landing Position", "flight_check": "flaps_down", "optional": "1"},
            ),
        ),
        "defensive_cms": (
            "Attacker Countermeasures Dispense",
            "cms_on",
            (
                {"title": "Dispense Flares", "instruction": "Release IR flares.", "command_query": "Countermeasures Flares Dispense", "optional": "1"},
                {"title": "Dispense Chaff", "instruction": "Release radar chaff.", "command_query": "Countermeasures Chaff Dispense", "optional": "1"},
            ),
        ),
    },
    "F-5E-3_FC": {
        "cold_start": (
            "F-5E FC Cold Start",
            "rpm>=60",
            (
                {"title": "Electric Power ON", "instruction": "Switch Electric Power ON.", "command_query": "Electric Power Switch", "optional": "1"},
                {"title": "Start Engines", "instruction": "Command Engines Start.", "command_query": "Engines Start", "flight_check": "rpm>=60"},
            ),
        ),
        "takeoff": (
            "F-5E FC Takeoff & Clean Up",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Retract Landing Gear Up on positive climb.", "command_query": "Landing Gear Up", "flight_check": "gear_up"},
                {"title": "Flaps UP", "instruction": "Retract Flaps Up.", "command_query": "Flaps Up", "flight_check": "flaps_up", "optional": "1"},
            ),
        ),
        "aa_lock": (
            "F-5E FC Search Radar & Lock",
            "radar_lock",
            (
                {"title": "BVR Air-to-Air Mode", "instruction": "Select (2) Air-to-Air Beyond Visual Range Modes.", "command_query": "(2) Air-to-Air Beyond Visual Range Modes"},
                {"title": "Radar Emit ON", "instruction": "Toggle Radar On/Off.", "command_query": "Radar On/Off"},
                {"title": "Lock Target", "instruction": "Command Target Lock on radar return.", "command_query": "Target Lock"},
            ),
        ),
        "lock_next_target": (
            "F-5E FC Drop & Lock Next Target",
            "radar_lock",
            (
                {"title": "Return To Search", "instruction": "Drop current lock.", "command_query": "Radar - Return To Search", "optional": "1"},
                {"title": "Lock Next Target", "instruction": "Lock next target.", "command_query": "Target Lock"},
            ),
        ),
        "bfm_dogfight": (
            "F-5E FC WVR Dogfight Bore & Gun",
            "radar_lock",
            (
                {"title": "Close Air Combat Bore Mode", "instruction": "Select (4) Close Air Combat Bore Mode.", "command_query": "(4) Close Air Combat Bore Mode"},
                {"title": "Select Cannon", "instruction": "Select Cannon.", "command_query": "Cannon", "optional": "1"},
            ),
        ),
        "a2g_strike": (
            "F-5E FC Air-to-Ground Strike Setup",
            "airborne",
            (
                {"title": "Air-to-Ground Mode", "instruction": "Select (7) Air-to-Ground Modes.", "command_query": "(7) Air-to-Ground Modes"},
            ),
        ),
        "landing": (
            "F-5E FC Approach & Landing Setup",
            "gear_down",
            (
                {"title": "Airbrake ON (<250 kt)", "instruction": "Deploy Airbrake On.", "command_query": "Airbrake On", "flight_check": "speed<250", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Extend Landing Gear Down.", "command_query": "Landing Gear Down", "flight_check": "gear_down"},
                {"title": "Landing Flaps", "instruction": "Extend Flaps Landing Position.", "command_query": "Flaps Landing Position", "flight_check": "flaps_down", "optional": "1"},
            ),
        ),
    },
    "FC2024_GUN": {
        "cold_start": (
            "FC2024 Classic Jet Cold Start",
            "rpm>=60",
            (
                {"title": "Electric Power ON", "instruction": "Switch Electric Power ON.", "command_query": "Electric Power Switch", "optional": "1"},
                {"title": "Start Engines", "instruction": "Command Engines Start.", "command_query": "Engines Start", "flight_check": "rpm>=60"},
            ),
        ),
        "takeoff": (
            "FC2024 Classic Jet Takeoff",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Retract Landing Gear Up.", "command_query": "Landing Gear Up", "flight_check": "gear_up"},
                {"title": "Flaps UP", "instruction": "Retract Flaps Up.", "command_query": "Flaps Up", "flight_check": "flaps_up", "optional": "1"},
            ),
        ),
        "a2g_strike": (
            "FC2024 Classic Jet Guns / Attack",
            "airborne",
            (
                {"title": "Select Cannon", "instruction": "Select Cannon / Gunsight.", "command_query": "Cannon"},
            ),
        ),
        "landing": (
            "FC2024 Classic Jet Landing Setup",
            "gear_down",
            (
                {"title": "Landing Gear DOWN", "instruction": "Extend Landing Gear Down.", "command_query": "Landing Gear Down", "flight_check": "gear_down"},
                {"title": "Landing Flaps", "instruction": "Extend Flaps Landing Position.", "command_query": "Flaps Landing Position", "flight_check": "flaps_down", "optional": "1"},
            ),
        ),
    },
    "A-4E-C": {
        "cold_start": (
            "A-4E-C Skyhawk Cold Start",
            "rpm>=60",
            (
                {"title": "Starter & Fuel", "instruction": "Press Starter Button and advance throttle to IGN/IDLE.", "control_query": "Starter", "command_query": "Starter", "flight_check": "rpm>=60", "optional": "1"},
                {"title": "Close Canopy", "instruction": "Close Canopy.", "control_query": "Canopy", "command_query": "Canopy", "optional": "1"},
            ),
        ),
        "carrier_launch": (
            "A-4E-C Skyhawk Carrier Launch",
            "airborne",
            (
                {"title": "Flaps DOWN", "instruction": "Set Flap Handle DOWN.", "control_query": "Flap Handle", "command_query": "Flap Handle - DOWN", "flight_check": "flaps_down"},
                {"title": "Catapult Hook-Up & Salute", "instruction": "Run to 100% MIL and Pilot Salute.", "command_query": "Pilot Salute", "flight_check": "rpm>=90"},
            ),
        ),
        "takeoff": (
            "A-4E-C Skyhawk Takeoff",
            "airborne",
            (
                {"title": "Flaps HALF", "instruction": "Lower flaps for takeoff.", "control_query": "Flap Handle", "command_query": "Flap Handle - DOWN", "flight_check": "flaps_down", "optional": "1"},
                {"title": "Gear UP", "instruction": "Raise Landing Gear Handle UP on positive climb.", "control_query": "Landing Gear", "command_query": "Landing Gear Handle - UP", "flight_check": "gear_up"},
            ),
        ),
        "a2g_strike": (
            "A-4E-C Skyhawk Weapons Arm",
            "armed",
            (
                {"title": "Master Arm ON", "instruction": "Flip Master Arm Switch ON.", "control_query": "Master Arm", "command_query": "Master Armament Switch - ON"},
                {"title": "Gunsight Power", "instruction": "Increase Gunsight Light brightness for attack run.", "control_query": "Gunsight", "command_query": "Gunsight Light Control - Rotary Increment", "optional": "1"},
            ),
        ),
        "landing": (
            "A-4E-C Skyhawk Landing Setup",
            "gear_down",
            (
                {"title": "Speedbrake EXTEND", "instruction": "Slow below 220 kt.", "command_query": "Speedbrake", "flight_check": "speed<250", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Drop Landing Gear Handle.", "control_query": "Landing Gear", "command_query": "Landing Gear Handle - DOWN", "flight_check": "gear_down"},
                {"title": "Flaps FULL", "instruction": "Set Flap Handle DOWN.", "control_query": "Flap Handle", "command_query": "Flap Handle - DOWN", "flight_check": "flaps_down"},
            ),
        ),
    },
    "P-51D": {
        "cold_start": (
            "P-51D Mustang Cold Start",
            "rpm>=60",
            (
                {"title": "Battery & Generator ON", "instruction": "Flip Battery and Generator ON.", "control_query": "Battery", "command_query": "Battery"},
                {"title": "Fuel Shut-Off & Booster", "instruction": "Open Fuel Shut-Off Valve and set Booster ON.", "control_query": "Fuel Booster", "command_query": "Fuel Booster On/Off", "optional": "1"},
                {"title": "Starter", "instruction": "Engage Starter with Magnetos BOTH and Mixture RUN.", "control_query": "Starter Activate", "command_query": "Starter Activate", "flight_check": "rpm>=60", "optional": "1"},
            ),
        ),
        "takeoff": (
            "P-51D Mustang Takeoff",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Retract Landing Gear Control Handle on positive climb.", "control_query": "Landing Gear Control Handle", "command_query": "Landing Gear Control Handle", "flight_check": "gear_up"},
            ),
        ),
        "a2g_strike": (
            "P-51D K-14 Gunsight & Arm",
            "armed",
            (
                {"title": "Gun Control ON", "instruction": "Switch Gun/Camera Control ON.", "control_query": "Gun/Camera Control", "command_query": "Gun/Camera Control"},
                {"title": "K-14 Gunsight ON", "instruction": "Power the K-14 Gyro Gunsight ON.", "control_query": "Gunsight On/Off", "command_query": "Gunsight On/Off", "optional": "1"},
            ),
        ),
        "landing": (
            "P-51D Mustang Three-Point Landing",
            "gear_down",
            (
                {"title": "Landing Gear DOWN", "instruction": "Slow <170 mph and lower Landing Gear.", "control_query": "Landing Gear Control Handle", "command_query": "Landing Gear Control Handle", "flight_check": "gear_down"},
                {"title": "Flaps FULL", "instruction": "Lower full Flaps <165 mph.", "control_query": "Flaps Control Handle", "command_query": "Flaps Control Handle", "flight_check": "flaps_down", "optional": "1"},
            ),
        ),
    },
    "F-22A": {
        "cold_start": (
            "F-22A Raptor Cold Start",
            "rpm>=60",
            (
                {"title": "Battery & APU", "instruction": "Enable Battery and APU Start.", "command_query": "Battery", "optional": "1"},
                {"title": "Engines Start", "instruction": "Command Engines Start.", "command_query": "Engines Start", "flight_check": "rpm>=60"},
            ),
        ),
        "takeoff": (
            "F-22A Raptor Takeoff",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Raise Landing Gear Up on positive climb.", "command_query": "Landing Gear Up", "flight_check": "gear_up"},
            ),
        ),
        "aa_lock": (
            "F-22A BVR Radar Lock",
            "radar_lock",
            (
                {"title": "Master Arm ON", "instruction": "Arm Master Arm.", "command_query": "Master Arm", "optional": "1"},
                {"title": "BVR Mode & Radar ON", "instruction": "Select (2) Air-to-Air BVR and Radar On/Off.", "command_query": "(2) Air-to-Air Beyond Visual Range Modes"},
                {"title": "Target Lock", "instruction": "Lock bandit with Target Lock.", "command_query": "Target Lock"},
            ),
        ),
        "lock_next_target": (
            "F-22A Lock Next Target",
            "radar_lock",
            (
                {"title": "Drop Current Lock", "instruction": "Return To Search.", "command_query": "Return To Search", "optional": "1"},
                {"title": "Target Lock", "instruction": "Lock next bandit.", "command_query": "Target Lock"},
            ),
        ),
        "landing": (
            "F-22A Raptor Landing Setup",
            "gear_down",
            (
                {"title": "Airbrake ON", "instruction": "Slow below 250 kt.", "command_query": "Airbrake On", "flight_check": "speed<250", "optional": "1"},
                {"title": "Landing Gear DOWN", "instruction": "Lower Landing Gear Down.", "command_query": "Landing Gear Down", "flight_check": "gear_down"},
            ),
        ),
    },
    "BMS_F16": {
        "takeoff": (
            "BMS F-16C Takeoff & Clean Up",
            "airborne",
            (
                {"title": "Gear UP", "instruction": "Toggle Landing Gear UP (<250 kt).", "command_query": "sim:bms:AFGearToggle", "flight_check": "gear_up", "keybind": "G"},
            ),
        ),
        "aa_lock": (
            "BMS F-16C Active FCR TWS Search & Lock",
            "radar_lock",
            (
                {"title": "ICP Master Mode A-A", "instruction": "Press ICP A-A Master Mode.", "command_query": "sim:bms:SimICPAA"},
                {"title": "Master Arm ON", "instruction": "Cycle Master Arm switch ON.", "command_query": "sim:bms:SimStepMasterArm"},
                {"title": "Radar Range Scale", "instruction": "Step FCR radar range to match bandit picture.", "command_query": "sim:bms:SimRadarRangeStepUp", "optional": "1"},
                {"title": "TMS Right (TWS / ACM Bug)", "instruction": "Press TMS Right to bug/track contact.", "command_query": "sim:bms:SimTMSRight", "keybind": "TMS Right"},
                {"title": "TMS Up (STT Lock)", "instruction": "Press TMS Up to lock bugged target.", "command_query": "sim:bms:SimTMSUp", "keybind": "TMS Up"},
            ),
        ),
        "lock_next_target": (
            "BMS F-16C TWS Step & Lock Next Target",
            "radar_lock",
            (
                {"title": "ICP Master Mode A-A", "instruction": "Ensure ICP A-A Master Mode is active.", "command_query": "sim:bms:SimICPAA"},
                {"title": "Step Next TWS Track (TMS Right)", "instruction": "Press TMS Right to step bugged track to next bandit.", "command_query": "sim:bms:SimTMSRight", "keybind": "TMS Right"},
                {"title": "Lock Next Target (TMS Up)", "instruction": "Press TMS Up to STT lock the stepped bandit.", "command_query": "sim:bms:SimTMSUp", "keybind": "TMS Up"},
            ),
        ),
        "bfm_dogfight": (
            "BMS F-16C Dogfight Override & ACM 30x20",
            "radar_lock",
            (
                {"title": "Dogfight Override", "instruction": "Enter Dogfight Override (SRM/Gun funnel).", "command_query": "sim:bms:SimSelectSRMOverride"},
                {"title": "ACM 30x20 HUD Scan", "instruction": "Press TMS Right for 30x20 HUD auto-lock.", "command_query": "sim:bms:SimTMSRight"},
                {"title": "Master Arm ON", "instruction": "Cycle Master Arm switch ON.", "command_query": "sim:bms:SimStepMasterArm"},
            ),
        ),
        "a2g_strike": (
            "BMS F-16C A-G TGP & Laser Setup",
            "armed",
            (
                {"title": "ICP A-G Mode", "instruction": "Select ICP A-G Master Mode.", "command_query": "sim:bms:SimICPAG"},
                {"title": "Right HDPT Power", "instruction": "Power Right Hardpoint TGP.", "command_query": "sim:bms:SimRightHptPower", "optional": "1"},
                {"title": "Master Arm ON", "instruction": "Cycle Master Arm switch ON.", "command_query": "sim:bms:SimStepMasterArm"},
            ),
        ),
        "landing": (
            "BMS F-16C Approach & Landing Setup",
            "gear_down",
            (
                {"title": "Airbrake OUT", "instruction": "Extend Speedbrake below 250 kt.", "command_query": "sim:bms:AFBrakesOut", "flight_check": "speed<250", "optional": "1"},
                {"title": "Gear DOWN", "instruction": "Lower Landing Gear.", "command_query": "sim:bms:AFGearToggle", "flight_check": "gear_down", "keybind": "G"},
                {"title": "Master Arm SAFE", "instruction": "Verify Master Arm SAFE.", "command_query": "sim:bms:SimStepMasterArm", "optional": "1"},
            ),
        ),
        "defensive_cms": (
            "BMS F-16C Countermeasures Dispense",
            "cms_on",
            (
                {"title": "CMS Up Program", "instruction": "Dispense CMDS program.", "command_query": "sim:bms:SimCMSUp"},
            ),
        ),
    },
    "NUCLEAR_OPTION": {
        "aa_lock": (
            "Nuclear Option Radar & Target Lock",
            "radar_lock",
            (
                {"title": "Toggle Radar ON", "instruction": "Ensure radar is emitting.", "command_query": "sim:nuclear_option:radar", "optional": "1"},
                {"title": "Lock Target", "instruction": "Lock target ahead.", "command_query": "sim:nuclear_option:target"},
            ),
        ),
        "lock_next_target": (
            "Nuclear Option Cycle & Lock Next Target",
            "radar_lock",
            (
                {"title": "Deselect Current", "instruction": "Clear previous lock.", "command_query": "sim:nuclear_option:deselect", "optional": "1"},
                {"title": "Lock Next Target", "instruction": "Acquire next hostile contact.", "command_query": "sim:nuclear_option:target"},
            ),
        ),
        "landing": (
            "Nuclear Option Landing Setup",
            "gear_down",
            (
                {"title": "Airbrake", "instruction": "Extend airbrake to slow down.", "command_query": "sim:nuclear_option:airbrake", "flight_check": "speed<250", "optional": "1"},
                {"title": "Gear DOWN", "instruction": "Lower landing gear.", "command_query": "sim:nuclear_option:gear", "flight_check": "gear_down"},
            ),
        ),
        "defensive_cms": (
            "Nuclear Option Countermeasures",
            "cms_on",
            (
                {"title": "Dispense Countermeasures", "instruction": "Pop flares/chaff.", "command_query": "sim:nuclear_option:countermeasures"},
            ),
        ),
    },
}
