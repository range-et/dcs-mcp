# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure deterministic optical helmet halo state machine (no green, no text labels)."""

HaloState = Literal["hidden", "neutral", "voice", "warn", "alert"]

NEUTRAL_RGB: tuple[int, int, int] = (210, 215, 222)
VOICE_RGB: tuple[int, int, int] = (232, 240, 250)
WARN_RGB: tuple[int, int, int] = (255, 206, 64)
ALERT_RGB: tuple[int, int, int] = (255, 58, 48)
