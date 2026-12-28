# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded SQLite request-linked trace and explicit pilot feedback persistence."""

_SCHEMA_LOCK = threading.Lock()
_MIGRATED_DBS: set[str] = set()
