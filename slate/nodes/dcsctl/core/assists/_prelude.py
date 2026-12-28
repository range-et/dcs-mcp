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
    "aim_9",
    "aim9",
    "r_73",
    "p_73",
    "r_60",
    "p_60",
    "r_27t",
    "r_27et",
    "p_27t",
    "p_27te",
    "magic",
    "r_550",
    "pl_5",
    "pl_8",
    "python",
    "iris_t",
    "asraam",
    "igla",
    "stinger",
    "strela",
    "fim_92",
    "9m31",
    "9m37",
    "9m39",
    "mistral",
    "mim_72",
)
