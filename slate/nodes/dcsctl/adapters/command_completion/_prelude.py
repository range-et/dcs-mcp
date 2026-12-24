# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only completion suggestions derived from installed control labels."""

_cache: dict[tuple[str, str, str], tuple[float, tuple[str, ...]]] = {}
_lock = threading.Lock()
