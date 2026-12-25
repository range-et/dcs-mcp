# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure formatting and wire-protocol helpers for the DCS top-center HUD readout."""

HudTone = Literal["listening", "thinking", "ok", "warn", "error"]
HUD_TONES: tuple[HudTone, ...] = ("listening", "thinking", "ok", "warn", "error")
HUD_MAX_CHARS = 220
HUD_MAX_TITLE_CHARS = 48
HUD_MAX_TTL_S = 30
_ID_RE = re.compile(r"^[0-9-]{1,64}$")
