# SPDX-License-Identifier: GPL-3.0-or-later
"""dcsctl: a local, CLI-first controller-setup companion for DCS World.

Layout:

- ``dcsctl.core``: pure, deterministic logic and Pydantic boundary models. No I/O
  beyond what callers pass in, no platform APIs.
- ``dcsctl.adapters``: filesystem, Windows, and (later) DCS integrations.
- ``dcsctl.cli`` / ``dcsctl.output``: the ``dcsctl`` command and its JSON envelope.
"""

from importlib.metadata import version

__version__ = version("dcsctl")
