# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulator-agnostic flight context, threat state, and deterministic Auto-CMS assists."""

SimId = Literal["dcs", "bms", "nuclear_option"]
SUPPORTED_SIMS: tuple[SimId, ...] = ("dcs", "bms", "nuclear_option")
CmsActionKind = Literal["none", "chaff", "flare", "both"]

DEFAULT_LAUNCH_COOLDOWN_S = 2.0
DEFAULT_LOCK_COOLDOWN_S = 4.0
DEFAULT_BINGO_FLOOR = 4
MIN_AIRBORNE_AGL_FT = 50.0
