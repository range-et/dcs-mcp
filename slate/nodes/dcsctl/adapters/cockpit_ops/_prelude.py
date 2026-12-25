# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared Joker cockpit ops adapter tools for chat, slash commands, LLM, and MCP."""

_CONFIRM_LOCK = threading.Lock()
_PENDING_CONFIRMATIONS: dict[tuple[str, str], PendingConfirmation] = {}
_AWACS_MODES = frozenset({"picture", "bogey_dope", "declare", "bullseye", "divert"})
