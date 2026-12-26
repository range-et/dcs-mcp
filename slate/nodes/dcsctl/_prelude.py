# SPDX-License-Identifier: GPL-3.0-or-later
"""dcsctl: Joker, a text command line for DCS World with chat, terminal and MCP front ends.

Layout:

- ``dcsctl.core``: pure, deterministic logic and Pydantic boundary models. No I/O
  beyond what callers pass in, no platform APIs.
- ``dcsctl.adapters``: filesystem, Windows, DCS runtime, chat, MCP and mission integrations.
- ``dcsctl.cli`` / ``dcsctl.output``: the ``dcsctl`` tools command and its JSON envelope.
"""

__version__ = version("dcsctl")
