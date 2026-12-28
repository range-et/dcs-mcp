# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulator-agnostic flight context, threat state, and deterministic Auto-CMS assists."""

SimId = Literal["dcs", "bms", "nuclear_option"]
SUPPORTED_SIMS: tuple[SimId, ...] = ("dcs", "bms", "nuclear_option")
CmsActionKind = Literal["none", "chaff", "flare", "both"]

DEFAULT_LAUNCH_COOLDOWN_S = 2.0
DEFAULT_LOCK_COOLDOWN_S = 4.0
DEFAULT_BINGO_FLOOR = 4
MIN_AIRBORNE_AGL_FT = 50.0
IR_MISSILE_TOKENS: tuple[str, ...] = (
    "aim-9",
    "aim9",
    "r-73",
    "r_73",
    "r-60",
    "r_60",
    "r-27t",
    "r-27et",
    "r_27t",
    "r_27et",
    "magic",
    "r-550",
    "pl-5",
    "pl-8",
    "python",
    "iris-t",
    "asraam",
    "igla",
    "stinger",
    "strela",
    "fim-92",
    "9m31",
    "9m37",
    "9m39",
    "mistral",
    "mim-72",
)
