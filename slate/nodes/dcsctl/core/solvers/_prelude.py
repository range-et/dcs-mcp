# SPDX-License-Identifier: GPL-3.0-or-later
"""Unified simulator-invariant flight PID, Auto-Dodge, and radar grid-search solvers."""

SolverMode = Literal["navigate", "intercept", "dogfight", "approach", "a2g_runin", "evade"]

METERS_PER_NM = 1852.0
STALL_IAS_FLOOR_KT = 165.0
STALL_AOA_LIMIT_DEG = 14.0
GCAS_AGL_FLOOR_FT = 600.0
DODGE_AGL_FLOOR_FT = 1500.0
