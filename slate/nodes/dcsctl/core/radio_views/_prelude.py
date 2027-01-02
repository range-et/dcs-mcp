# SPDX-License-Identifier: GPL-3.0-or-later
"""Verified DCS radio comms menu steps and desktop view commands (no VR)."""

RADIO_MENU_IDS: dict[str, int] = {
    "open": 179,
    "menu": 179,
    "comms": 179,
    "switch": 979,
    "common": 980,
    "hookup": 120,
    "salute": 238,
    "awacs_home": 267,
    "awacs_tanker": 268,
    "awacs_bogey": 269,
    "awacs_picture": 270,
    "f1": 966,
    "f2": 967,
    "f3": 968,
    "f4": 969,
    "f5": 970,
    "f6": 971,
    "f7": 972,
    "f8": 973,
    "f9": 974,
    "f10": 975,
    "f11": 976,
    "f12": 977,
    "back": 976,
    "exit": 977,
    "close": 977,
}

RADIO_PRESETS: dict[str, tuple[str, ...]] = {
    "flight": ("open", "f1"),
    "wingman": ("open", "f2"),
    "atc": ("open", "f5"),
    "tanker": ("open", "f6"),
    "awacs": ("open", "f7"),
    "ground_crew": ("open", "f8"),
    "f10_other": ("open", "f10"),
}

# Verified desktop-only DCS LoSetCommand IDs (no VR).
DESKTOP_VIEW_COMMANDS: dict[str, tuple[int, str]] = {
    "cockpit": (7, "F1 Cockpit view"),
    "f1": (7, "F1 Cockpit view"),
    "external": (8, "F2 External aircraft view"),
    "f2": (8, "F2 External aircraft view"),
    "flyby": (9, "F3 Fly-By view"),
    "f3": (9, "F3 Fly-By view"),
    "chase": (150, "F4 Chase view"),
    "f4": (150, "F4 Chase view"),
    "nearest_aircraft": (14, "F5 Nearest aircraft view"),
    "f5": (14, "F5 Nearest aircraft view"),
    "weapon": (149, "F6 Weapon view"),
    "f6": (149, "F6 Weapon view"),
    "ground": (12, "F7 Ground unit view"),
    "f7": (12, "F7 Ground unit view"),
    "ship": (13, "F9 Ship view"),
    "f9": (13, "F9 Ship view"),
    "map": (15, "F10 Theater map view"),
    "f10": (15, "F10 Theater map view"),
    "free_cam": (11, "F11 Free camera"),
    "f11": (11, "F11 Free camera"),
    "hud_only": (326, "HUD-only view toggle"),
    "zoom_normal": (177, "Zoom normal"),
    "kneeboard": (1587, "Kneeboard ON/OFF"),
    "active_pause": (816, "Active Pause toggle"),
    "labels": (261, "All labels toggle"),
    "scores": (360, "Scoreboard toggle"),
}

MAX_RADIO_STEPS = 6
