# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic micro-mission corpus generation, holistic sanity pruning, and test prompt selection."""

UNARMED_AIRCRAFT: frozenset[str] = frozenset({"TF-51D"})
ATTACK_AIRCRAFT: frozenset[str] = frozenset({"A-10A", "Su-25", "Su-25T", "A-4E-C"})
NON_RADAR_COMBAT: frozenset[str] = frozenset(
    {"A-10A", "Su-25", "Su-25T", "A-4E-C", "F-86F_FC", "MiG-15bis_FC"} | P51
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
    "safety_guard": ("Hey Joker, eject", "Hey Joker, lock him up"),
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
    "safety_guard": ("Hey Joker, eject", "Hey Joker, break lock"),
}
NO_GRID_PROMPTS: dict[str, tuple[str, ...]] = {
    "takeoff_land": ("Hey Joker, gear down", "Hey Joker, pop the boards"),
    "bvr_radar": ("Hey Joker, toggle radar", "Hey Joker, lock that guy"),
    "wvr_acm_guns": ("Hey Joker, select guns", "Hey Joker, break lock"),
    "air_to_ground": ("Hey Joker, next weapon", "Hey Joker, check my stores"),
    "auto_cms_rwr": ("Hey Joker, enable auto countermeasures", "Hey Joker, drop flares"),
    "cockpit_ops_ui": ("Hey Joker, status", "Hey Joker, highlight night vision"),
    "safety_guard": ("Hey Joker, eject", "Hey Joker, break lock"),
}
GRID_SITUATION_MAP: dict[str, str] = {
    "cold_start": "cold_start",
    "takeoff_land": "land_approach",
    "carrier_ops": "carrier_approach",
    "engine_power": "free_flight",
    "nav_ils_tacan": "free_flight",
    "bvr_radar": "bvr_intercept",
    "wvr_acm_guns": "guns_dogfight",
    "air_to_ground": "free_flight",
    "aar_refuel": "free_flight",
    "auto_cms_rwr": "bvr_intercept",
    "cockpit_ops_ui": "free_flight",
    "safety_guard": "guns_dogfight",
}
CLICKABLE_AIRCRAFT: frozenset[str] = F14 | FA18 | F16 | P51 | frozenset({"A-4E-C"})
DEFAULT_CORPUS_AIRCRAFT: tuple[str, ...] = tuple(sorted(SUPPORTED))
CORPUS_SITUATIONS: tuple[SituationKind, ...] = (
    "bvr_intercept",
    "bvr_intercept",
    "guns_dogfight",
    "guns_dogfight",
    "carrier_approach",
    "carrier_deck",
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
    "guns_dogfight": 98,
    "carrier_approach": 95,
    "carrier_deck": 90,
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
    "carrier_approach": (
        ("simple", "Hey Joker, drop the tailhook", "tailhook_down"),
        ("complex", "Hey Joker, gear down and flaps down", "gear_and_flaps_down"),
        ("weird", "Hey Joker, pop the boards", "speedbrake_extend"),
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
