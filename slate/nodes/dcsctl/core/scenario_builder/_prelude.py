# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand DCS Caucasus .miz scenario builder and deterministic random situation generator."""

WeatherPreset = Literal["clear", "scattered", "overcast", "storm", "windy", "fog"]
SituationKind = Literal[
    "free_flight",
    "cold_start",
    "land_approach",
    "carrier_deck",
    "carrier_approach",
    "guns_dogfight",
    "bvr_intercept",
    "airshow",
]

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
MODERN_BANDITS: tuple[str, ...] = ("MiG-29A", "Su-27", "F-5E-3_FC", "MiG-29S")
WARBIRD_BANDITS: tuple[str, ...] = ("P-51D", "F-86F_FC", "MiG-15bis_FC")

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
    "approach": ("Turning Point", "Turning Point", 1800.0, 115.0),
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
        (3, "{E8069896-8435-4B90-95C0-01A03AE6E400}"),
        (8, "{E8069896-8435-4B90-95C0-01A03AE6E400}"),
        (9, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "Su-33": (
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (4, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (9, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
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
        (2, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
        (3, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (5, "{9B25D316-0434-4954-868F-D51DB1A38DF0}"),
        (6, "{FBC29BFE-3D24-4C64-B81D-941239D12249}"),
    ),
    "F-22A": (
        (3, "{AIM-120C-7}"),
        (4, "{AIM-120C-7}"),
        (8, "{AIM-120C-7}"),
        (9, "{AIM-120C-7}"),
    ),
}
