# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure formatting and wire-protocol helpers for the cross-sim adaptive HUD readout."""

HudTone = Literal["listening", "thinking", "ok", "warn", "error"]
HUD_TONES: tuple[HudTone, ...] = ("listening", "thinking", "ok", "warn", "error")
HUD_MAX_CHARS = 480
HUD_MAX_TITLE_CHARS = 48
HUD_MAX_TTL_S = 120
_ID_RE = re.compile(r"^[0-9-]{1,64}$")
_UNVERIFIED_RE = re.compile(r"\s*Aircraft effect unverified;\s*no retry\.?", re.IGNORECASE)
_SENT_RELEASED_RE = re.compile(r":\s*sent and released\.?", re.IGNORECASE)
