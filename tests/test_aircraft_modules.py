# SPDX-License-Identifier: GPL-3.0-or-later
"""Module registry, read-only module detection and independent execution diagnostics."""

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import chat_backend
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.aircraft_modules import F14, F16, FA18, FC3, MODULES, P51, SUPPORTED, module_for
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


def test_registry_has_one_module_per_variant_and_fc3_includes_f15() -> None:
    assert "F-15C" in FC3
    assert "P-51D" in P51
    assert "F-14B" in F14
    assert "FA-18C_hornet" in FA18
    assert "F-16C_50" in F16
    assert len(SUPPORTED) == sum(len(module.aircraft) for module in MODULES)
    for module in MODULES:
        for aircraft in module.aircraft:
            assert module_for(aircraft) is module
        assert module.light(module.lights[0][0]) is not None
        assert module.command(module.native[0][0]) is not None
        assert module.command("unknown.action") is None
        assert module.light("unknown_kind") is None
    assert module_for("") is None
    assert module_for("Unknown") is None


def test_detection_reports_no_profile_stale_menu_known_and_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "configure" in chat_backend.detected_module("")
    assert "fresh" in chat_backend.detected_module(str(tmp_path))
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    status = folder / "status.txt"
    status.write_text("protocol=1\naircraft=F-15C\nsession=one\n")
    assert "Module: FC3" in chat_backend.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=F-14B\nsession=two\n")
    assert "Module: F-14" in chat_backend.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=FA-18C_hornet\nsession=three\n")
    assert "Module: FA-18C" in chat_backend.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=F-16C_50\nsession=four\n")
    assert "Module: F-16C" in chat_backend.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=Other\n")
    assert "unsupported" in chat_backend.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=\n")
    assert "waiting for a cockpit" in chat_backend.detected_module(str(tmp_path))
    monkeypatch.setattr(chat_backend, "bridge_status", MagicMock(side_effect=OSError("busy")))
    assert "unavailable" in chat_backend.detected_module(str(tmp_path))
    monkeypatch.setattr(time, "time", lambda: status.stat().st_mtime + 4)
    assert "fresh" in chat_backend.detected_module(str(tmp_path))


def test_debug_reports_blocked_checks_without_disabling_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(router="relay", debug_execution=True, cockpit_commands=True))
    worker = MagicMock(side_effect=InvalidInputError("stale hook status"))
    monkeypatch.setattr(chat_backend, "_relay_reply", worker)
    result = chat_backend.respond(store, store.new_chat(), "full throttle", threading.Event())
    assert "[Debug]" in result
    assert "Blocked: stale hook status" in result
    worker.side_effect = InterruptedError("cancelled")
    with pytest.raises(InterruptedError):
        chat_backend.respond(store, "chat", "full throttle", threading.Event())
