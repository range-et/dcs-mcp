# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogue-derived command prompts and bounded active coach sessions."""

_pending: dict[tuple[str, str], Any] = {}
_coach_sessions: dict[tuple[str, str], tuple[Any, Any, str, str, float]] = {}
_lock = threading.Lock()
