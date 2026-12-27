# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand DCS Caucasus .miz scenario builder and deterministic random situation generator."""

WeatherPreset = Literal["clear", "scattered", "overcast", "storm", "windy", "fog"]
SituationKind = Literal[
    "free_flight",
    "cold_start",
    "land_approach",
    "carrier_deck",
    "carrier_approach",
    "carrier_case3_night",
    "guns_dogfight",
    "bfm_fox2",
    "bvr_intercept",
    "bomber_intercept",
    "ag_cas_strike",
    "tgp_lgb_strike",
    "sead_strike",
    "anti_ship_strike",
    "aar_tanker",
    "emergency_divert",
    "airshow",
]
ALL_SITUATIONS: tuple[SituationKind, ...] = (
    "free_flight",
    "cold_start",
    "land_approach",
    "carrier_deck",
    "carrier_approach",
    "carrier_case3_night",
    "guns_dogfight",
    "bfm_fox2",
    "bvr_intercept",
    "bomber_intercept",
    "ag_cas_strike",
    "tgp_lgb_strike",
    "sead_strike",
    "anti_ship_strike",
    "aar_tanker",
    "emergency_divert",
    "airshow",
)
WeaponsMode = Literal[
    "default",
    "guns_only",
    "combat",
    "unarmed",
    "wvr_missile",
    "ag_strike",
    "sead",
    "anti_ship",
]
GroundTargetKind = Literal["", "armor_convoy", "sam_site", "naval_ship"]

CAUCASUS_AIRFIELDS: dict[str, dict[str, float | int | str]] = {
    "vaziani": {
        "airdrome_id": 31,
        "x": -319340.84,
        "y": 903865.75,
        "alt": 465.0,
        "heading": -1.02,
        "parking": "70",
        "parking_id": "71",
    },
    "batumi": {
        "airdrome_id": 22,
        "x": -356101.72,
        "y": 618304.81,
        "alt": 10.0,
        "heading": 0.62,
        "parking": "3",
        "parking_id": "08",
    },
    "kobuleti": {
        "airdrome_id": 24,
        "x": -318123.44,
        "y": 635840.13,
        "alt": 18.0,
        "heading": 2.95,
        "parking": "25",
        "parking_id": "19",
    },
}

WAREHOUSES_LUA = (
    'warehouses = {\n["airports"] = {\n'
    '[22] = { ["coalition"] = "BLUE", ["unlimitedFuel"] = true, ["unlimitedMunitions"] = true, ["unlimitedAircrafts"] = true },\n'
    '[24] = { ["coalition"] = "BLUE", ["unlimitedFuel"] = true, ["unlimitedMunitions"] = true, ["unlimitedAircrafts"] = true },\n'
    '[31] = { ["coalition"] = "BLUE", ["unlimitedFuel"] = true, ["unlimitedMunitions"] = true, ["unlimitedAircrafts"] = true },\n'
    '},\n["warehouses"] = {\n'
    '[100] = { ["coalition"] = "blue", ["unlimitedFuel"] = true, ["unlimitedMunitions"] = true, ["unlimitedAircrafts"] = true },\n'
    '},\n}\n'
)

CARRIER_POS: dict[str, float] = {
    "x": -323715.0,
    "y": 552000.0,
    "heading": 0.0,
    "speed": 12.85,
}
MARITIME_TARGET_POS: dict[str, float] = {
    "x": -332000.0,
    "y": 580000.0,
    "heading": 1.57,
}

CARRIER_CAPABLE: dict[str, Literal["Stennis", "KUZNECOW"]] = {
    "FA-18C_hornet": "Stennis",
    "F-14A-135-GR": "Stennis",
    "F-14B": "Stennis",
    "F-14BU": "Stennis",
    "A-4E-C": "Stennis",
    "Su-33": "KUZNECOW",
}

WARBIRD_AIRCRAFT: frozenset[str] = frozenset(
    {"P-51D", "P-51D-30-NA", "TF-51D", "F-86F_FC", "MiG-15bis_FC"}
)
PROP_WARBIRDS: frozenset[str] = frozenset({"P-51D", "P-51D-30-NA", "TF-51D"})
UNARMED_AIRCRAFT: frozenset[str] = frozenset({"TF-51D"})
BVR_CAPABLE: frozenset[str] = frozenset(
    {
        "F-15C",
        "F-16C_50",
        "FA-18C_hornet",
        "F-14A-135-GR",
        "F-14B",
        "F-14BU",
        "Su-27",
        "Su-33",
        "J-11A",
        "MiG-29A",
        "MiG-29G",
        "MiG-29S",
        "F-22A",
    }
)
WVR_MISSILE_CAPABLE: frozenset[str] = BVR_CAPABLE | frozenset(
    {"F-5E-3_FC", "F-86F_FC", "A-4E-C", "A-10A", "Su-25", "Su-25T"}
)
AG_CAPABLE: frozenset[str] = SUPPORTED - frozenset({"F-15C", "TF-51D"})
TGP_LGB_CAPABLE: frozenset[str] = frozenset(
    {"F-14A-135-GR", "F-14B", "F-14BU", "F-16C_50", "FA-18C_hornet", "Su-25T", "Su-25"}
)
SEAD_CAPABLE: frozenset[str] = frozenset(
    {"F-16C_50", "FA-18C_hornet", "Su-25T", "A-4E-C", "A-10A"}
)
ANTI_SHIP_CAPABLE: frozenset[str] = frozenset(
    {"FA-18C_hornet", "F-16C_50", "F-14B", "F-14BU", "Su-33", "Su-25T", "A-4E-C", "A-10A"}
)
DROGUE_AAR_AIRCRAFT: frozenset[str] = frozenset(
    {"FA-18C_hornet", "F-14A-135-GR", "F-14B", "F-14BU", "Su-33", "A-4E-C"}
)
AAR_CAPABLE: frozenset[str] = DROGUE_AAR_AIRCRAFT | frozenset(
    {"F-15C", "F-16C_50", "F-22A", "A-10A"}
)
BOMBER_INTERCEPT_CAPABLE: frozenset[str] = BVR_CAPABLE | frozenset({"F-5E-3_FC"})
MODERN_BANDITS: tuple[str, ...] = ("MiG-29A", "Su-27", "F-5E-3_FC", "MiG-29S")
WARBIRD_BANDITS: tuple[str, ...] = ("P-51D", "F-86F_FC", "MiG-15bis_FC")
RED_BOMBERS: tuple[str, ...] = ("Tu-95MS",)

TIME_PRESETS_S: dict[str, int] = {
    "dawn": 21600,
    "morning": 32400,
    "noon": 43200,
    "sunset": 66600,
    "dusk": 70200,
    "night": 79200,
}

# (preset, base_m, density, iprecptns, w_gnd, w_2k, w_8k, turb, fog_on, fog_vis, fog_thick, vis_m)
WEATHER_PRESETS: dict[WeatherPreset, tuple[str, int, int, int, int, int, int, int, bool, int, int, int]] = {
    "clear": ("Preset1", 4500, 1, 0, 2, 4, 8, 0, False, 0, 0, 80000),
    "scattered": ("Preset14", 2800, 5, 0, 5, 9, 14, 8, False, 0, 0, 60000),
    "overcast": ("Preset23", 1200, 9, 0, 7, 12, 18, 12, False, 0, 0, 25000),
    "storm": ("RainyPreset3", 840, 10, 2, 12, 18, 24, 20, True, 2500, 800, 12000),
    "windy": ("Preset8", 3000, 4, 0, 11, 16, 25, 18, False, 0, 0, 50000),
    "fog": ("Preset21", 600, 8, 0, 2, 5, 10, 4, True, 1800, 600, 8000),
}

METERS_PER_NM = 1852.0
METERS_PER_FOOT = 0.3048

START_MODE_WP: dict[str, tuple[str, str, float | None, float]] = {
    "cold": ("TakeOffParking", "From Parking Area", None, 138.9),
    "hot": ("TakeOffParkingHot", "From Parking Area Hot", None, 138.9),
    "runway": ("TakeOff", "From Runway", None, 138.9),
    "airborne": ("Turning Point", "Turning Point", 4500.0, 210.0),
    "approach": ("Turning Point", "Turning Point", 2400.0, 120.0),
}

AIRCRAFT_MOD_DIRS: dict[str, tuple[str, ...]] = {
    "F-15C": ("f-15c", "flaming cliffs"),
    "A-10A": ("a-10a", "flaming cliffs"),
    "Su-25": ("su-25a", "su-25", "flaming cliffs"),
    "Su-25T": ("su-25t",),
    "Su-27": ("su-27", "flaming cliffs"),
    "Su-33": ("su-33", "flaming cliffs"),
    "J-11A": ("su-27", "j-11a", "flaming cliffs"),
    "MiG-29A": ("mig-29", "flaming cliffs"),
    "MiG-29G": ("mig-29", "flaming cliffs"),
    "MiG-29S": ("mig-29", "flaming cliffs"),
    "F-5E-3_FC": ("f-5e_fc", "f-5e-3_fc"),
    "F-86F_FC": ("f-86_fc", "f-86f_fc"),
    "MiG-15bis_FC": ("mig-15bis_fc",),
    "P-51D": ("p-51d",),
    "P-51D-30-NA": ("p-51d",),
    "TF-51D": ("tf-51d",),
    "F-14A-135-GR": ("f14", "f-14"),
    "F-14B": ("f14", "f-14"),
    "F-14BU": ("f14bu", "f-14bu"),
    "FA-18C_hornet": ("fa-18c", "fa-18c_hornet"),
    "F-16C_50": ("f-16c", "f-16c_50"),
    "A-4E-C": ("a-4e-c",),
    "F-22A": ("f-22a",),
}

COMBAT_PYLONS: dict[str, tuple[tuple[int, str], ...]] = {
    "F-16C_50": (
        (1, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (2, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (3, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (7, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (8, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (9, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
    ),
    "FA-18C_hornet": (
        (1, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (2, "{LAU-115 - AIM-7M}"),
        (3, "{LAU-115 - AIM-7M}"),
        (4, "{C8E06185-7CD6-4C90-959F-044679E90751}"),
        (6, "{C8E06185-7CD6-4C90-959F-044679E90751}"),
        (7, "{LAU-115 - AIM-7M}"),
        (8, "{LAU-115 - AIM-7M}"),
        (9, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
    ),
    "F-14B": (
        (1, "{LAU-138 wtip - AIM-9M}"),
        (2, "{SHOULDER AIM-7M}"),
        (4, "{AIM_54C_Mk47}"),
        (5, "{AIM_54C_Mk47}"),
        (6, "{AIM_54C_Mk47}"),
        (7, "{AIM_54C_Mk47}"),
        (9, "{SHOULDER AIM-7M}"),
        (10, "{LAU-138 wtip - AIM-9M}"),
    ),
    "F-14A-135-GR": (
        (1, "{LAU-138 wtip - AIM-9M}"),
        (2, "{SHOULDER AIM-7M}"),
        (4, "{AIM_54C_Mk47}"),
        (5, "{AIM_54C_Mk47}"),
        (6, "{AIM_54C_Mk47}"),
        (7, "{AIM_54C_Mk47}"),
        (9, "{SHOULDER AIM-7M}"),
        (10, "{LAU-138 wtip - AIM-9M}"),
    ),
    "F-14BU": (
        (1, "{LAU-138 wtip - AIM-9M}"),
        (2, "{SHOULDER AIM-7M}"),
        (4, "{AIM_54C_Mk47}"),
        (5, "{AIM_54C_Mk47}"),
        (6, "{AIM_54C_Mk47}"),
        (7, "{AIM_54C_Mk47}"),
        (9, "{SHOULDER AIM-7M}"),
        (10, "{LAU-138 wtip - AIM-9M}"),
    ),
    "F-15C": (
        (1, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (3, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (4, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (5, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (7, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (8, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (9, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (11, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
    ),
    "Su-27": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{E8069896-8435-4B90-95C0-01A03AE6E400}"),
        (8, "{E8069896-8435-4B90-95C0-01A03AE6E400}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "J-11A": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{B4C01D60-A8A3-4237-BD72-CA7655BC0FE9}"),
        (8, "{B4C01D60-A8A3-4237-BD72-CA7655BC0FE9}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "Su-33": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (4, "{E8069896-8435-4B90-95C0-01A03AE6E400}"),
        (9, "{E8069896-8435-4B90-95C0-01A03AE6E400}"),
        (10, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (11, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29A": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (5, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29G": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (5, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29S": (
        (2, "{B4C01D60-A8A3-4237-BD72-CA7655BC0FE9}"),
        (3, "{B4C01D60-A8A3-4237-BD72-CA7655BC0FE9}"),
        (5, "{B4C01D60-A8A3-4237-BD72-CA7655BC0FE9}"),
        (6, "{B4C01D60-A8A3-4237-BD72-CA7655BC0FE9}"),
    ),
    "F-22A": (
        (3, "{AIM-120C-7}"),
        (4, "{AIM-120C-7}"),
        (8, "{AIM-120C-7}"),
        (9, "{AIM-120C-7}"),
    ),
}

WVR_MISSILE_PYLONS: dict[str, tuple[tuple[int, str], ...]] = {
    "F-16C_50": (
        (1, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (2, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (8, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (9, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
    ),
    "FA-18C_hornet": (
        (1, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (2, "LAU-115_2*LAU-127_AIM-9M"),
        (8, "LAU-115_2*LAU-127_AIM-9M"),
        (9, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
    ),
    "F-14B": ((1, "{LAU-138 wtip - AIM-9M}"), (10, "{LAU-138 wtip - AIM-9M}")),
    "F-14A-135-GR": ((1, "{LAU-138 wtip - AIM-9M}"), (10, "{LAU-138 wtip - AIM-9M}")),
    "F-14BU": ((1, "{LAU-138 wtip - AIM-9M}"), (10, "{LAU-138 wtip - AIM-9M}")),
    "F-15C": (
        (1, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (3, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (9, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (11, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
    ),
    "Su-27": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (10, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "J-11A": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (10, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "Su-33": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (11, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (12, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29A": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (5, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29G": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (5, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29S": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (5, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "F-5E-3_FC": ((1, "{AIM-9P5}"), (7, "{AIM-9P5}")),
    "F-86F_FC": ((5, "{GAR-8}"), (6, "{GAR-8}")),
    "A-4E-C": ((1, "{AIM-9P5-ON-ADAPTER}"), (5, "{AIM-9P5-ON-ADAPTER}")),
    "A-10A": ((11, "{DB434044-F5D0-4F1F-9BA9-B73027E18DD3}"),),
    "Su-25T": (
        (2, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (10, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "Su-25": (
        (1, "{682A481F-0CB5-4693-A382-D00DD4A156D7}"),
        (10, "{682A481F-0CB5-4693-A382-D00DD4A156D7}"),
    ),
    "F-22A": ((1, "{AIM9X-BLKII}"), (11, "{AIM9X-BLKII}")),
}

AG_STRIKE_PYLONS: dict[str, tuple[tuple[int, str], ...]] = {
    "F-16C_50": (
        (1, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (2, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (3, "{DB769D48-67D7-42ED-A2BE-108D566C8B1E}"),
        (7, "{DB769D48-67D7-42ED-A2BE-108D566C8B1E}"),
        (8, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (9, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (11, "{A111396E-D3E8-4b9c-8AC9-2432489304D5}"),
    ),
    "FA-18C_hornet": (
        (1, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (3, "{BRU33_2X_GBU-12}"),
        (4, "{AN_ASQ_228}"),
        (7, "{BRU33_2X_GBU-12}"),
        (9, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
    ),
    "F-14B": (
        (1, "{LAU-138 wtip - AIM-9M}"),
        (2, "{SHOULDER AIM-7M}"),
        (3, "{F14-300gal}"),
        (4, "{BRU-32 GBU-12}"),
        (5, "{BRU-32 GBU-12}"),
        (6, "{BRU-32 GBU-12}"),
        (7, "{BRU-32 GBU-12}"),
        (8, "{F14-300gal}"),
        (9, "{F14-LANTIRN-TP}"),
        (10, "{LAU-138 wtip - AIM-9M}"),
    ),
    "F-14A-135-GR": (
        (1, "{LAU-138 wtip - AIM-9M}"),
        (2, "{SHOULDER AIM-7M}"),
        (3, "{F14-300gal}"),
        (4, "{BRU-32 GBU-12}"),
        (5, "{BRU-32 GBU-12}"),
        (6, "{BRU-32 GBU-12}"),
        (7, "{BRU-32 GBU-12}"),
        (8, "{F14-300gal}"),
        (9, "{F14-LANTIRN-TP}"),
        (10, "{LAU-138 wtip - AIM-9M}"),
    ),
    "F-14BU": (
        (1, "{LAU-138 wtip - AIM-9M}"),
        (2, "{SHOULDER AIM-7M}"),
        (3, "{F14-300gal}"),
        (4, "{BRU-32 GBU-38}"),
        (5, "{BRU-32 GBU-12}"),
        (6, "{BRU-32 GBU-38}"),
        (7, "{BRU-32 GBU-12}"),
        (8, "{F14-300gal}"),
        (9, "{F14-LANTIRN-TP}"),
        (10, "{LAU-138 wtip - AIM-9M}"),
    ),
    "A-10A": (
        (1, "{6D21ECEA-F85B-4E8D-9D51-31DC9B8AA4EF}"),
        (3, "{69DC8AE7-8F77-427B-B8AA-B19D3F478B66}"),
        (4, "{BCE4E030-38E9-423E-98ED-24BE3DA87C32}"),
        (8, "{BCE4E030-38E9-423E-98ED-24BE3DA87C32}"),
        (9, "{69DC8AE7-8F77-427B-B8AA-B19D3F478B66}"),
        (11, "{DB434044-F5D0-4F1F-9BA9-B73027E18DD3}"),
    ),
    "Su-25T": (
        (2, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{79D73885-0801-45a9-917F-C90FE1CE3DFC}"),
        (4, "{F789E86A-EE2E-4E6B-B81E-D5E5F903B6ED}"),
        (6, "{B1EF6B0E-3D91-4047-A7A5-A99E7D8B4A8B}"),
        (8, "{F789E86A-EE2E-4E6B-B81E-D5E5F903B6ED}"),
        (9, "{79D73885-0801-45a9-917F-C90FE1CE3DFC}"),
        (10, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "Su-25": (
        (1, "{682A481F-0CB5-4693-A382-D00DD4A156D7}"),
        (3, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (4, "{79D73885-0801-45a9-917F-C90FE1CE3DFC}"),
        (7, "{79D73885-0801-45a9-917F-C90FE1CE3DFC}"),
        (8, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (10, "{682A481F-0CB5-4693-A382-D00DD4A156D7}"),
    ),
    "Su-33": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (4, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (9, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (11, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "Su-27": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (4, "{37DCC01E-9E02-432F-B61D-10C166CA2798}"),
        (7, "{37DCC01E-9E02-432F-B61D-10C166CA2798}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "J-11A": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (4, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (7, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29A": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (5, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29G": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (5, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "MiG-29S": (
        (1, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (2, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (5, "{3C612111-C7AD-476E-8A8E-2485812F4E5C}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "F-5E-3_FC": (
        (1, "{AIM-9P5}"),
        (2, "{BCE4E030-38E9-423E-98ED-24BE3DA87C32}"),
        (6, "{BCE4E030-38E9-423E-98ED-24BE3DA87C32}"),
        (7, "{AIM-9P5}"),
    ),
    "A-4E-C": (
        (1, "{LAU3_FFAR_MK1HE}"),
        (3, "{Mk-82_MER_6_C}"),
        (5, "{LAU3_FFAR_MK1HE}"),
    ),
    "F-22A": (
        (1, "{AIM9X-BLKII}"),
        (5, "{GBU32_JDAM}"),
        (7, "{GBU32_JDAM}"),
        (11, "{AIM9X-BLKII}"),
    ),
    "P-51D": ((2, "{HVAR}"), (4, "{AN-M64}"), (7, "{AN-M64}"), (9, "{HVAR}")),
    "P-51D-30-NA": ((2, "{HVAR}"), (4, "{AN-M64}"), (7, "{AN-M64}"), (9, "{HVAR}")),
    "F-86F_FC": ((2, "{HVARx2}"), (4, "{F86ANM64}"), (7, "{F86ANM64}"), (9, "{HVARx2}")),
    "MiG-15bis_FC": ((1, "FAB_100M"), (2, "FAB_100M")),
}

SEAD_PYLONS: dict[str, tuple[tuple[int, str], ...]] = {
    "F-16C_50": (
        (1, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (2, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (3, "{B06DD79A-F21E-4EB9-BD9D-AB3844618C93}"),
        (7, "{B06DD79A-F21E-4EB9-BD9D-AB3844618C93}"),
        (8, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (9, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (10, "{AN_ASQ_213}"),
    ),
    "FA-18C_hornet": (
        (1, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
        (2, "{B06DD79A-F21E-4EB9-BD9D-AB3844618C93}"),
        (3, "{B06DD79A-F21E-4EB9-BD9D-AB3844618C93}"),
        (7, "{B06DD79A-F21E-4EB9-BD9D-AB3844618C93}"),
        (8, "{B06DD79A-F21E-4EB9-BD9D-AB3844618C93}"),
        (9, "{5CE2FF2A-645A-4197-B48D-8720AC69394F}"),
    ),
    "Su-25T": (
        (2, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (5, "{B5CA9846-776E-4230-B4FD-8BCC9BFB1676}"),
        (6, "{0519A264-0AB6-11d6-9193-00A0249B6F00}"),
        (7, "{B5CA9846-776E-4230-B4FD-8BCC9BFB1676}"),
        (10, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "A-4E-C": (
        (1, "{F3EFE0AB-E91A-42D8-9CA2-B63C91ED570A}"),
        (2, "{LAU_34_AGM_45A}"),
        (4, "{LAU_34_AGM_45A}"),
        (5, "{F3EFE0AB-E91A-42D8-9CA2-B63C91ED570A}"),
    ),
    "A-10A": (
        (1, "{6D21ECEA-F85B-4E8D-9D51-31DC9B8AA4EF}"),
        (3, "{69DC8AE7-8F77-427B-B8AA-B19D3F478B66}"),
        (9, "{69DC8AE7-8F77-427B-B8AA-B19D3F478B66}"),
        (11, "{DB434044-F5D0-4F1F-9BA9-B73027E18DD3}"),
    ),
}

ANTI_SHIP_PYLONS: dict[str, tuple[tuple[int, str], ...]] = {
    "FA-18C_hornet": (
        (1, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
        (2, "{AGM_84D}"),
        (3, "{AGM_84D}"),
        (4, "{AN_ASQ_228}"),
        (7, "{AGM_84D}"),
        (8, "{AGM_84D}"),
        (9, "{6CEB49FC-DED8-4DED-B053-E1F033FF72D3}"),
    ),
    "F-16C_50": (
        (1, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (3, "{444BA8AE-82A7-4345-842E-76154EFCCA46}"),
        (7, "{444BA8AE-82A7-4345-842E-76154EFCCA46}"),
        (9, "{40EF17B7-F508-45de-8566-6FFECC0C1AB8}"),
        (11, "{A111396E-D3E8-4b9c-8AC9-2432489304D5}"),
    ),
    "F-14B": AG_STRIKE_PYLONS["F-14B"],
    "F-14BU": AG_STRIKE_PYLONS["F-14BU"],
    "Su-33": AG_STRIKE_PYLONS["Su-33"],
    "Su-25T": (
        (2, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (4, "{F789E86A-EE2E-4E6B-B81E-D5E5F903B6ED}"),
        (8, "{F789E86A-EE2E-4E6B-B81E-D5E5F903B6ED}"),
        (10, "{CBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "A-4E-C": (
        (2, "{AB8B8299-F1CC-4359-89B5-2172E0CF4A5A}"),
        (3, "{AB8B8299-F1CC-4359-89B5-2172E0CF4A5A}"),
        (4, "{AB8B8299-F1CC-4359-89B5-2172E0CF4A5A}"),
    ),
    "A-10A": (
        (3, "{69DC8AE7-8F77-427B-B8AA-B19D3F478B66}"),
        (4, "{AB8B8299-F1CC-4359-89B5-2172E0CF4A5A}"),
        (8, "{AB8B8299-F1CC-4359-89B5-2172E0CF4A5A}"),
        (9, "{69DC8AE7-8F77-427B-B8AA-B19D3F478B66}"),
    ),
}

PYLON_LOADOUTS: dict[str, dict[str, tuple[tuple[int, str], ...]]] = {
    "combat": COMBAT_PYLONS,
    "wvr_missile": WVR_MISSILE_PYLONS,
    "ag_strike": AG_STRIKE_PYLONS,
    "sead": SEAD_PYLONS,
    "anti_ship": ANTI_SHIP_PYLONS,
}

SITUATION_DEFAULTS: dict[str, dict[str, Any]] = {
    "cold_start": {"start_mode": "cold"},
    "land_approach": {"start_mode": "approach", "include_awacs": False},
    "bfm_fox2": {
        "weapons_mode": "wvr_missile",
        "bandit_count": 1,
        "bandit_distance_nm": 4.0,
        "bandit_altitude_ft": 16000.0,
    },
    "bomber_intercept": {
        "weapons_mode": "combat",
        "bandit_aircraft": "Tu-95MS",
        "bandit_count": 1,
        "bandit_distance_nm": 35.0,
        "bandit_altitude_ft": 28000.0,
    },
    "ag_cas_strike": {
        "airfield": "vaziani",
        "weapons_mode": "ag_strike",
        "ground_target": "armor_convoy",
        "target_distance_nm": 10.0,
    },
    "tgp_lgb_strike": {
        "airfield": "vaziani",
        "weapons_mode": "ag_strike",
        "ground_target": "armor_convoy",
        "target_distance_nm": 12.0,
    },
    "sead_strike": {
        "airfield": "vaziani",
        "weapons_mode": "sead",
        "ground_target": "sam_site",
        "target_distance_nm": 14.0,
    },
    "anti_ship_strike": {
        "airfield": "batumi",
        "weapons_mode": "anti_ship",
        "ground_target": "naval_ship",
        "target_distance_nm": 15.0,
    },
    "aar_tanker": {"include_tanker": True, "include_awacs": False},
    "emergency_divert": {"fuel_fraction": 0.18, "include_awacs": False},
}
