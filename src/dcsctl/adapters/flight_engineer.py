# SPDX-License-Identifier: GPL-3.0-or-later
"""Compatibility facade forwarding Slate-compiled adapter calls to ``dcsctl.assists``."""

from __future__ import annotations

import threading
from typing import Any

from dcsctl.assists import auto_radar as _auto_radar
from dcsctl.assists import checklist_runner as _checklist_runner
from dcsctl.assists import flight_engineer as _flight_engineer
from dcsctl.core.chat import ChatSettings


def execute_power_mode(settings: ChatSettings, mode: str, stop: threading.Event) -> str:
    return _flight_engineer.execute_power_mode(settings, mode, stop)


def handle_checklist_tool(
    settings: ChatSettings, arguments: dict[str, Any], stop: threading.Event
) -> str:
    return _checklist_runner.handle_checklist_tool(settings, arguments, stop)


def handle_radar_tool(
    settings: ChatSettings, name: str, arguments: dict[str, Any], stop: threading.Event
) -> str:
    return _auto_radar.handle_radar_tool(settings, name, arguments, stop)


__all__ = [
    "execute_power_mode",
    "handle_checklist_tool",
    "handle_radar_tool",
]
