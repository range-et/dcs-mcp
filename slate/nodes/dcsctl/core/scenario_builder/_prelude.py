# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand DCS Caucasus .miz scenario builder for installed modules."""

CAUCASUS_AIRFIELDS: dict[str, dict[str, float | int]] = {
    "vaziani": {"airdrome_id": 31, "x": -319340.84, "y": 903865.75, "alt": 465.0, "heading": -1.02},
    "batumi": {"airdrome_id": 20, "x": -220592.33, "y": 564391.97, "alt": 13.0, "heading": 0.59},
    "kobuleti": {"airdrome_id": 24, "x": -317948.0, "y": 635697.0, "alt": 18.0, "heading": 1.18},
}

TIME_PRESETS_S: dict[str, int] = {
    "dawn": 21600,
    "morning": 32400,
    "noon": 43200,
    "sunset": 66600,
    "night": 79200,
}

METERS_PER_NM = 1852.0
METERS_PER_FOOT = 0.3048

START_MODE_WP: dict[str, tuple[str, str, float | None, float]] = {
    "cold": ("TakeOffParking", "From Parking Area", None, 0.0),
    "hot": ("TakeOffParkingHot", "From Parking Area Hot", None, 0.0),
    "runway": ("TakeOff", "From Runway", None, 0.0),
    "airborne": ("Turning Point", "Turning Point", 4500.0, 210.0),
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
