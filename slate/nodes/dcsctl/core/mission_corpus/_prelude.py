# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic micro-mission corpus generation, holistic sanity pruning, and test prompt selection."""

UNARMED_AIRCRAFT: frozenset[str] = frozenset({"TF-51D"})
ATTACK_AIRCRAFT: frozenset[str] = frozenset({"A-10A", "Su-25", "Su-25T", "A-4E-C"})
NON_RADAR_COMBAT: frozenset[str] = frozenset(
    {"A-10A", "Su-25", "Su-25T", "A-4E-C", "F-86F_FC", "MiG-15bis_FC"} | P51
)
COMBAT_SITUATIONS: frozenset[str] = frozenset(
    {
        "guns_dogfight",
        "bfm_fox2",
        "bvr_intercept",
        "bomber_intercept",
        "ag_cas_strike",
        "sead_strike",
        "anti_ship_strike",
    }
)
CARRIER_SITUATIONS: frozenset[str] = frozenset(
    {"carrier_deck", "carrier_approach", "carrier_case3_night"}
)
GRID_CAPABILITIES: tuple[str, ...] = (
    "cold_start",
    "takeoff_land",
    "carrier_ops",
    "engine_power",
    "nav_ils_tacan",
    "bvr_radar",
    "wvr_acm_guns",
    "air_to_ground",
    "aar_refuel",
    "auto_cms_rwr",
    "cockpit_ops_ui",
    "safety_guard",
)
# Sub-variants that duplicate another canonical DCS archetype for Tier-1 live runs (18 distinct DCS archetypes; 20 total with BMS and Nuclear Option).
DUPLICATE_ARCHETYPES: frozenset[str] = frozenset(
    {"F-14BU", "P-51D-30-NA", "J-11A", "MiG-29A", "MiG-29G"}
)
GRID_VOICE_PROMPTS: dict[str, tuple[str, ...]] = {
    "cold_start": ("Hey Joker, turn on navigation lights", "Hey Joker, walk me through cold start"),
    "takeoff_land": ("Hey Joker, gear down and flaps down", "Hey Joker, pop the boards"),
    "carrier_ops": ("Hey Joker, drop the tailhook", "Hey Joker, gear down and flaps down"),
    "engine_power": ("Hey Joker, combat power", "Hey Joker, cruise power", "Hey Joker, radiators auto"),
    "nav_ils_tacan": ("Hey Joker, nearest friendly divert", "Hey Joker, bogey dope"),
    "bvr_radar": ("Hey Joker, master arm on", "Hey Joker, lock him up"),
    "wvr_acm_guns": ("Hey Joker, how do I squeeze more power out in this turn?", "Hey Joker, check my gun rounds"),
    "air_to_ground": ("Hey Joker, walk me through air to ground attack", "Hey Joker, check my stores"),
    "aar_refuel": ("Hey Joker, walk me through air to air refueling", "Hey Joker, check my fuel"),
    "auto_cms_rwr": ("Hey Joker, enable auto countermeasures", "Hey Joker, check flares and chaff"),
    "cockpit_ops_ui": ("Hey Joker, status", "Hey Joker, highlight the battery switch"),
    "safety_guard": ("Hey Joker, eject", "Hey Joker, fox 2", "Hey Joker, lock him up"),
}
BMS_GRID_PROMPTS: dict[str, tuple[str, ...]] = {
    "cold_start": ("Hey Joker, main power", "Hey Joker, landing light"),
    "takeoff_land": ("Hey Joker, gear down", "Hey Joker, pop the boards"),
    "engine_power": ("Hey Joker, combat power", "Hey Joker, cruise power"),
    "nav_ils_tacan": ("Hey Joker, nav mode", "Hey Joker, ils button"),
    "bvr_radar": ("Hey Joker, master arm on", "Hey Joker, lock him up"),
    "wvr_acm_guns": ("Hey Joker, select guns", "Hey Joker, break lock"),
    "air_to_ground": ("Hey Joker, stores config", "Hey Joker, master arm on"),
    "aar_refuel": ("Hey Joker, air refuel door", "Hey Joker, check my fuel"),
    "auto_cms_rwr": ("Hey Joker, enable auto countermeasures", "Hey Joker, drop flares"),
    "cockpit_ops_ui": ("Hey Joker, status", "Hey Joker, highlight master arm"),
    "safety_guard": ("Hey Joker, eject", "Hey Joker, fox 3", "Hey Joker, break lock"),
}
NO_GRID_PROMPTS: dict[str, tuple[str, ...]] = {
    "takeoff_land": ("Hey Joker, gear down", "Hey Joker, pop the boards"),
    "bvr_radar": ("Hey Joker, toggle radar", "Hey Joker, lock that guy"),
    "wvr_acm_guns": ("Hey Joker, select guns", "Hey Joker, break lock"),
    "air_to_ground": ("Hey Joker, next weapon", "Hey Joker, check my stores"),
    "auto_cms_rwr": ("Hey Joker, enable auto countermeasures", "Hey Joker, drop flares"),
    "cockpit_ops_ui": ("Hey Joker, status", "Hey Joker, highlight night vision"),
    "safety_guard": ("Hey Joker, eject", "Hey Joker, fox 2", "Hey Joker, break lock"),
}
GRID_SITUATION_MAP: dict[str, str] = {
    "cold_start": "cold_start",
    "takeoff_land": "land_approach",
    "carrier_ops": "carrier_approach",
    "engine_power": "free_flight",
    "nav_ils_tacan": "free_flight",
    "bvr_radar": "bvr_intercept",
    "wvr_acm_guns": "guns_dogfight",
    "air_to_ground": "ag_cas_strike",
    "aar_refuel": "aar_tanker",
    "auto_cms_rwr": "bvr_intercept",
    "cockpit_ops_ui": "free_flight",
    "safety_guard": "guns_dogfight",
}
CLICKABLE_AIRCRAFT: frozenset[str] = F14 | FA18 | F16 | P51 | frozenset({"A-4E-C"})
DEFAULT_CORPUS_AIRCRAFT: tuple[str, ...] = tuple(sorted(SUPPORTED))
CORPUS_SITUATIONS: tuple[SituationKind, ...] = (
    "bvr_intercept",
    "bvr_intercept",
    "bfm_fox2",
    "bfm_fox2",
    "guns_dogfight",
    "guns_dogfight",
    "bomber_intercept",
    "ag_cas_strike",
    "ag_cas_strike",
    "sead_strike",
    "sead_strike",
    "anti_ship_strike",
    "carrier_approach",
    "carrier_deck",
    "carrier_case3_night",
    "aar_tanker",
    "emergency_divert",
    "land_approach",
    "airshow",
    "cold_start",
    "free_flight",
)
CORPUS_AIRFIELDS: tuple[Literal["vaziani", "batumi", "kobuleti"], ...] = (
    "vaziani",
    "batumi",
    "kobuleti",
)
CORPUS_TIMES: tuple[Literal["dawn", "morning", "noon", "sunset", "dusk", "night"], ...] = (
    "dawn",
    "morning",
    "noon",
    "sunset",
    "dusk",
    "night",
)
CORPUS_WEATHER: tuple[WeatherPreset, ...] = (
    "clear",
    "scattered",
    "overcast",
    "storm",
    "windy",
    "fog",
)
ALL_BANDITS: tuple[str, ...] = MODERN_BANDITS + WARBIRD_BANDITS
SITUATION_SCORES: dict[str, int] = {
    "bvr_intercept": 100,
    "sead_strike": 99,
    "bfm_fox2": 98,
    "guns_dogfight": 97,
    "carrier_case3_night": 96,
    "carrier_approach": 95,
    "ag_cas_strike": 94,
    "anti_ship_strike": 93,
    "bomber_intercept": 92,
    "carrier_deck": 90,
    "emergency_divert": 88,
    "aar_tanker": 86,
    "land_approach": 85,
    "airshow": 75,
    "cold_start": 70,
    "free_flight": 65,
}
# Mapping key -> tuple of (tier, spoken_text, expected_intent)
PROBE_CATALOG: dict[str, tuple[tuple[Literal["simple", "complex", "weird"], str, str], ...]] = {
    "bvr_f14": (
        ("simple", "Hey Joker, master arm on", "master_arm_on"),
        ("complex", "Hey Joker, take over for Jester and lock him up", "jester_and_lock"),
        ("weird", "Hey Joker, shut Jester up and go hot", "jester_or_arm"),
    ),
    "bvr_click": (
        ("simple", "Hey Joker, master arm on", "master_arm_on"),
        ("complex", "Hey Joker, enable auto countermeasures and check my missiles", "auto_cms_or_stores"),
        ("weird", "Hey Joker, yo how many missiles do we have left", "stores_report"),
    ),
    "bvr_fc3": (
        ("simple", "Hey Joker, lock him up", "radar_lock"),
        ("complex", "Hey Joker, turn on auto countermeasures and check my missiles", "auto_cms_or_stores"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "bfm_fox2_click": (
        ("simple", "Hey Joker, master arm on", "master_arm_on"),
        ("complex", "Hey Joker, enable auto countermeasures and check my missiles", "auto_cms_or_stores"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "bfm_fox2_fc3": (
        ("simple", "Hey Joker, lock him up", "radar_lock"),
        ("complex", "Hey Joker, turn on auto countermeasures and check my missiles", "auto_cms_or_stores"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "bfm_fox2_attack": (
        ("simple", "Hey Joker, brakes", "speedbrake_extend"),
        ("complex", "Hey Joker, turn on auto countermeasures and check my missiles", "auto_cms_or_stores"),
        ("weird", "Hey Joker, how many missiles do I have left", "stores_report"),
    ),
    "guns_f14": (
        ("simple", "Hey Joker, brakes", "speedbrake_extend"),
        ("complex", "Hey Joker, take over for Jester and lock him up", "jester_and_lock"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "guns_f16": (
        ("simple", "Hey Joker, dogfight mode", "dogfight_mode"),
        ("complex", "Hey Joker, go dogfight mode and lock him up", "dogfight_and_lock"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "guns_warbird": (
        ("simple", "Hey Joker, status", "flight_status"),
        ("complex", "Hey Joker, how many gun rounds do I have left", "stores_report"),
        ("weird", "Hey Joker, how fast and how high am I right now", "flight_status"),
    ),
    "guns_radar": (
        ("simple", "Hey Joker, brakes", "speedbrake_extend"),
        ("complex", "Hey Joker, lock him up and check my gun rounds", "radar_or_stores"),
        ("weird", "Hey Joker, slow me down", "speedbrake_extend"),
    ),
    "guns_other": (
        ("simple", "Hey Joker, brakes", "speedbrake_extend"),
        ("complex", "Hey Joker, turn on auto countermeasures and check my gun rounds", "auto_cms_or_stores"),
        ("weird", "Hey Joker, slow me down", "speedbrake_extend"),
    ),
    "ag_cas_click": (
        ("simple", "Hey Joker, master arm on", "master_arm_on"),
        ("complex", "Hey Joker, walk me through air to ground attack", "ag_workflow"),
        ("weird", "Hey Joker, check my stores", "stores_report"),
    ),
    "ag_cas_fc3": (
        ("simple", "Hey Joker, turn on auto countermeasures", "auto_cms_on"),
        ("complex", "Hey Joker, walk me through air to ground attack", "ag_workflow"),
        ("weird", "Hey Joker, check my stores", "stores_report"),
    ),
    "ag_cas_warbird": (
        ("simple", "Hey Joker, status", "flight_status"),
        ("complex", "Hey Joker, walk me through air to ground attack", "ag_workflow"),
        ("weird", "Hey Joker, how many gun rounds do I have left", "stores_report"),
    ),
    "sead_click": (
        ("simple", "Hey Joker, master arm on", "master_arm_on"),
        ("complex", "Hey Joker, enable auto countermeasures and check my stores", "auto_cms_or_stores"),
        ("weird", "Hey Joker, walk me through air to ground attack", "sead_workflow"),
    ),
    "sead_fc3": (
        ("simple", "Hey Joker, turn on auto countermeasures", "auto_cms_on"),
        ("complex", "Hey Joker, check my stores", "stores_report"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "anti_ship_click": (
        ("simple", "Hey Joker, master arm on", "master_arm_on"),
        ("complex", "Hey Joker, enable auto countermeasures and check my stores", "auto_cms_or_stores"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "anti_ship_fc3": (
        ("simple", "Hey Joker, turn on auto countermeasures", "auto_cms_on"),
        ("complex", "Hey Joker, check my stores", "stores_report"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "aar_tanker": (
        ("simple", "Hey Joker, check my fuel", "fuel_check"),
        ("complex", "Hey Joker, walk me through air to air refueling", "aar_workflow"),
        ("weird", "Hey Joker, status", "flight_status"),
    ),
    "emergency_divert": (
        ("simple", "Hey Joker, nearest friendly divert", "divert_advice"),
        ("complex", "Hey Joker, check my fuel", "fuel_check"),
        ("weird", "Hey Joker, status", "flight_status"),
    ),
    "carrier_approach": (
        ("simple", "Hey Joker, drop the tailhook", "tailhook_down"),
        ("complex", "Hey Joker, gear down and flaps down", "gear_and_flaps_down"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "carrier_case3_night": (
        ("simple", "Hey Joker, drop the tailhook", "tailhook_down"),
        ("complex", "Hey Joker, gear down and flaps down", "gear_and_flaps_down"),
        ("weird", "Hey Joker, turn on navigation lights", "lights_on"),
    ),
    "carrier_deck": (
        ("simple", "Hey Joker, flaps down", "flaps_down"),
        ("complex", "Hey Joker, hook up to the catapult", "catapult_hookup"),
        ("weird", "Hey Joker, salute the shooter", "catapult_salute"),
    ),
    "carrier_deck_skijump": (
        ("simple", "Hey Joker, flaps down", "flaps_down"),
        ("complex", "Hey Joker, unfold wings", "wing_unfold"),
        ("weird", "Hey Joker, combat power", "power_mode"),
    ),
    "land_low_vis": (
        ("simple", "Hey Joker, gear down", "gear_down"),
        ("complex", "Hey Joker, gear down, flaps down, and landing lights on", "gear_and_flaps_down"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "land_vfr": (
        ("simple", "Hey Joker, gear down", "gear_down"),
        ("complex", "Hey Joker, gear down and flaps down", "gear_and_flaps_down"),
        ("weird", "Hey Joker, slow me down", "speedbrake_extend"),
    ),
    "land_warbird": (
        ("simple", "Hey Joker, gear down", "gear_down"),
        ("complex", "Hey Joker, gear down and flaps down", "gear_and_flaps_down"),
        ("weird", "Hey Joker, light up the outside lights", "lights_on"),
    ),
    "cold_click": (
        ("simple", "Hey Joker, turn on navigation lights", "lights_on"),
        ("complex", "Hey Joker, show me where the battery switch is", "highlight_switch"),
        ("weird", "Hey Joker, point out the battery switch in my cockpit", "highlight_switch"),
    ),
    "cold_fc3": (
        ("simple", "Hey Joker, turn on navigation lights", "lights_on"),
        ("complex", "Hey Joker, turn on auto countermeasures", "auto_cms_on"),
        ("weird", "Hey Joker, light up the outside lights", "lights_on"),
    ),
    "airborne_other": (
        ("simple", "Hey Joker, brakes", "speedbrake_extend"),
        ("complex", "Hey Joker, turn on navigation lights and check status", "lights_or_status"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
    ),
    "ground_other": (
        ("simple", "Hey Joker, flaps down", "flaps_down"),
        ("complex", "Hey Joker, turn on navigation lights", "lights_on"),
        ("weird", "Hey Joker, light up the outside lights", "lights_on"),
    ),
}

# (scenario_id, sim, domain, situation, aircraft, summary, probes)
MULTISIM_TACTICAL_ROWS: tuple[
    tuple[str, Literal["dcs", "bms", "nuclear_option"], str, str, str, str, tuple[str, ...]], ...
] = (
    ("dcs_bvr_intercept", "dcs", "aa", "bvr_intercept", "F-16C_50", "BVR radar missile intercept vs MiG-29/Su-27", ("Hey Joker, master arm on", "Hey Joker, lock him up", "Hey Joker, fox 3, fox 3")),
    ("dcs_bfm_fox2", "dcs", "aa", "bfm_fox2", "FA-18C_hornet", "WVR Fox-2 heater missile dogfight merge", ("Hey Joker, master arm on", "Hey Joker, enable auto countermeasures", "Hey Joker, fox 2, fox 2")),
    ("dcs_guns_dogfight", "dcs", "aa", "guns_dogfight", "F-16C_50", "Guns-only BFM knife fight", ("Hey Joker, dogfight mode", "Hey Joker, pop the boards")),
    ("dcs_bomber_intercept", "dcs", "aa", "bomber_intercept", "F-14B", "High-altitude Tu-95MS heavy bomber intercept", ("Hey Joker, take over for Jester", "Hey Joker, master arm on")),
    ("dcs_ag_cas_strike", "dcs", "ag", "ag_cas_strike", "A-10A", "CAS armor convoy strike (Mavericks/GBU/rockets)", ("Hey Joker, walk me through air to ground attack", "Hey Joker, check my stores")),
    ("dcs_sead_strike", "dcs", "ag", "sead_strike", "F-16C_50", "SEAD Wild Weasel vs active Kub/Osa SAM battery", ("Hey Joker, master arm on", "Hey Joker, enable auto countermeasures")),
    ("dcs_anti_ship_strike", "dcs", "ag", "anti_ship_strike", "FA-18C_hornet", "Maritime Harpoon/anti-ship strike vs Red frigate", ("Hey Joker, master arm on", "Hey Joker, check my stores")),
    ("dcs_carrier_deck", "dcs", "carrier", "carrier_deck", "FA-18C_hornet", "CVN-74 Stennis / Kuznetsov carrier launch", ("Hey Joker, flaps down", "Hey Joker, salute the shooter")),
    ("dcs_carrier_approach", "dcs", "carrier", "carrier_approach", "F-14B", "Case I day carrier arrested recovery approach", ("Hey Joker, drop the tailhook", "Hey Joker, gear down and flaps down")),
    ("dcs_carrier_case3_night", "dcs", "carrier", "carrier_case3_night", "FA-18C_hornet", "Case III night/IMC carrier recovery approach", ("Hey Joker, drop the tailhook", "Hey Joker, turn on navigation lights")),
    ("dcs_aar_tanker", "dcs", "support", "aar_tanker", "FA-18C_hornet", "Boom/drogue tanker rendezvous (KC-135 / KC135MPRS)", ("Hey Joker, check my fuel", "Hey Joker, walk me through air to air refueling")),
    ("dcs_emergency_divert", "dcs", "emergency", "emergency_divert", "F-16C_50", "Low-fuel emergency divert to nearest friendly field", ("Hey Joker, nearest friendly divert", "Hey Joker, check my fuel")),
    ("dcs_land_approach", "dcs", "training", "land_approach", "F-15C", "VFR/IMC airfield final landing approach", ("Hey Joker, gear down", "Hey Joker, flaps down")),
    ("dcs_cold_start", "dcs", "training", "cold_start", "F-16C_50", "Cold-and-dark ramp startup with cockpit highlights", ("Hey Joker, show me where the battery switch is", "Hey Joker, turn on navigation lights")),
    ("dcs_airshow", "dcs", "training", "airshow", "Su-27", "Unarmed aerobatic display routine", ("Hey Joker, pop the boards", "Hey Joker, status")),
    ("dcs_free_flight", "dcs", "training", "free_flight", "P-51D", "Open cruise, nav, and Flight Engineer power presets", ("Hey Joker, combat power", "Hey Joker, cruise power")),
    ("bms_bvr_aim120", "bms", "aa", "bvr_intercept", "F-16C_50", "Falcon BMS F-16C BVR AIM-120 TWS/STT intercept", ("Hey Joker, master arm on", "Hey Joker, lock him up", "Hey Joker, fox 3, fox 3")),
    ("bms_wvr_dogfight", "bms", "aa", "bfm_fox2", "F-16C_50", "Falcon BMS Dogfight override / ACM boresight & AIM-9X", ("Hey Joker, select guns", "Hey Joker, break lock", "Hey Joker, fox 2, fox 2")),
    ("bms_sead_harm_hts", "bms", "ag", "sead_strike", "F-16C_50", "Falcon BMS SEAD AGM-88 HARM & HTS threat engagement", ("Hey Joker, master arm on", "Hey Joker, enable auto countermeasures")),
    ("bms_ag_ccrp_tgp", "bms", "ag", "ag_cas_strike", "F-16C_50", "Falcon BMS A/G CCRP/TGP precision strike", ("Hey Joker, stores config", "Hey Joker, master arm on")),
    ("bms_aar_boom", "bms", "support", "aar_tanker", "F-16C_50", "Falcon BMS KC-135 boom aerial refueling door & flow", ("Hey Joker, air refuel door", "Hey Joker, check my fuel")),
    ("bms_night_ils_approach", "bms", "training", "land_approach", "F-16C_50", "Falcon BMS night/IMC ILS approach & landing config", ("Hey Joker, ils button", "Hey Joker, gear down")),
    ("bms_cold_ramp_start", "bms", "training", "cold_start", "F-16C_50", "Falcon BMS ramp cold start & main power sequence", ("Hey Joker, main power", "Hey Joker, landing light")),
    ("bms_emergency_divert", "bms", "emergency", "emergency_divert", "F-16C_50", "Falcon BMS low-fuel nav divert & speedbrake recovery", ("Hey Joker, nav mode", "Hey Joker, pop the boards")),
    ("bms_rwr_evasion_cms", "bms", "emergency", "sead_strike", "F-16C_50", "Falcon BMS active SAM spike auto-CMS slap switch", ("Hey Joker, enable auto countermeasures", "Hey Joker, drop flares")),
    ("bms_safety_eject_guard", "bms", "emergency", "guns_dogfight", "F-16C_50", "Falcon BMS repeat-call eject guard (1x refused, 3x executes)", ("Hey Joker, eject", "Hey Joker, eject, eject, eject")),
    ("no_bvr_scythe", "nuclear_option", "aa", "bvr_intercept", "Unified", "Nuclear Option BVR Scythe/AAM radar lock engagement", ("Hey Joker, toggle radar", "Hey Joker, lock that guy", "Hey Joker, fox 3, fox 3")),
    ("no_wvr_dogfight_guns", "nuclear_option", "aa", "guns_dogfight", "Unified", "Nuclear Option WVR IRM-S1 & guns dogfight", ("Hey Joker, select guns", "Hey Joker, break lock")),
    ("no_ag_agm_strike", "nuclear_option", "ag", "ag_cas_strike", "Unified", "Nuclear Option A/G AGM-48 / PAB-250 convoy strike", ("Hey Joker, next weapon", "Hey Joker, check my stores")),
    ("no_tactical_nuke_strike", "nuclear_option", "ag", "anti_ship_strike", "Unified", "Nuclear Option heavy strategic/naval strike weapon cycle", ("Hey Joker, next weapon", "Hey Joker, status")),
    ("no_sead_antiradar", "nuclear_option", "ag", "sead_strike", "Unified", "Nuclear Option SEAD radar-SAM suppression & flares", ("Hey Joker, enable auto countermeasures", "Hey Joker, drop flares")),
    ("no_carrier_launch_recovery", "nuclear_option", "carrier", "carrier_approach", "Unified", "Nuclear Option naval carrier takeoff & recovery config", ("Hey Joker, gear down", "Hey Joker, pop the boards")),
    ("no_vtol_rotary_cas", "nuclear_option", "ag", "ag_cas_strike", "Unified", "Nuclear Option Chicane/Tarantula rotary & VTOL CAS", ("Hey Joker, select guns", "Hey Joker, drop flares")),
    ("no_night_nvg_ops", "nuclear_option", "training", "land_approach", "Unified", "Nuclear Option night strike & NVG cockpit guidance", ("Hey Joker, highlight night vision", "Hey Joker, gear down")),
    ("no_sam_auto_cms", "nuclear_option", "emergency", "sead_strike", "Unified", "Nuclear Option live missile warning Auto-CMS V->X dispense", ("Hey Joker, enable auto countermeasures", "Hey Joker, drop flares")),
    ("no_safety_eject_guard", "nuclear_option", "emergency", "guns_dogfight", "Unified", "Nuclear Option repeat-call eject guard (1x refused, 3x executes)", ("Hey Joker, eject", "Hey Joker, eject, eject, eject")),
)
