# SPDX-License-Identifier: GPL-3.0-or-later
"""Module selection, shared semantic mapping and independent execution diagnostics."""

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import chat_backend, command_routing, module_commands, native_commands
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.aircraft_modules import F14, FC3, MODULES, P51, SUPPORTED, module_for
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.natural_commands import Airbrake, CatalogAction, Flaps, Gear, Lights, Throttle


def test_registry_has_one_module_per_variant_and_fc3_includes_f15() -> None:
    assert "F-15C" in FC3
    assert len(SUPPORTED) == sum(len(module.aircraft) for module in MODULES)
    for module in MODULES:
        for aircraft in module.aircraft:
            assert module_for(aircraft) is module
    assert module_for("") is None
    assert module_for("Unknown") is None


@pytest.mark.parametrize("aircraft", sorted(P51 | F14))
@pytest.mark.parametrize("phrase", ["gear up", "gear down", "flaps up", "flaps down"])
def test_shared_gear_and_flaps_use_available_device_bindings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aircraft: str, phrase: str
) -> None:
    monkeypatch.setattr(
        command_routing, "bridge_status", lambda _p: {"aircraft": aircraft, "session": "original"}
    )
    monkeypatch.setattr(module_commands, "live_session", lambda *_a: "original")
    if phrase.startswith("gear"):
        name = ("Gears " if aircraft in F14 else "Landing Gear ") + phrase.split()[1].title()
    else:
        name = phrase.title()
    catalogue = MagicMock(return_value=[native_commands.Binding("device", name, "Flight")])
    executor = MagicMock(return_value="sent. Aircraft effect unverified; no retry.")
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    monkeypatch.setattr(native_commands, "execute", executor)
    stop = threading.Event()
    settings = ChatSettings(router="deterministic", dcs_dir=str(tmp_path), cockpit_commands=True)
    assert "sent" in str(command_routing.reply(settings, phrase, stop))
    executor.assert_called_once_with(
        tmp_path, aircraft, "device", True, stop, expected_session="original"
    )


@pytest.mark.parametrize("aircraft", sorted(SUPPORTED))
@pytest.mark.parametrize(("setting", "value"), [("maximum", -1.0), ("idle", 1.0)])
def test_shared_throttle_resolves_installed_axis_for_every_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aircraft: str, setting: str, value: float
) -> None:
    catalogue = MagicMock(
        return_value=[native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis")]
    )
    axis = MagicMock(return_value="axis sent; effect unverified")
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    monkeypatch.setattr(native_commands, "execute_axis", axis)
    stop = threading.Event()
    result = module_commands.execute(
        tmp_path,
        aircraft,
        Throttle.model_validate({"setting": setting}),
        ChatSettings(cockpit_commands=True),
        stop,
        "original",
    )
    assert "unverified" in result
    catalogue.assert_called_once_with(tmp_path, aircraft)
    axis.assert_called_once_with(
        tmp_path, aircraft, "axis_a2004cdnil", value, True, stop, expected_session="original"
    )


@pytest.mark.parametrize(
    ("aircraft", "name"),
    [("F-15C", "Flaps Landing Position"), ("P-51D", "Flaps Down"), ("F-14B", "Flaps Down")],
)
def test_shared_flaps_uses_module_name_and_preserves_unavailable_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aircraft: str, name: str
) -> None:
    executor = MagicMock()
    monkeypatch.setattr(native_commands, "execute", executor)
    catalogue = MagicMock(
        return_value=[
            native_commands.Binding("FLAPS", name, "Flight", "requires cockpit device adapter")
        ]
    )
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    result = module_commands.execute(
        tmp_path,
        aircraft,
        Flaps(position="landing"),
        ChatSettings(cockpit_commands=True),
        threading.Event(),
        "one",
    )
    assert "requires cockpit device adapter" in result
    executor.assert_not_called()


@pytest.mark.parametrize("intent", [Airbrake(state="extend"), Throttle(setting="increase")])
def test_missing_module_capability_is_not_borrowed_from_fc3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, intent: Airbrake | Throttle
) -> None:
    catalogue = MagicMock()
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    result = module_commands.execute(
        tmp_path, "P-51D", intent, ChatSettings(cockpit_commands=True), threading.Event(), "one"
    )
    assert "no reviewed mapping" in result
    catalogue.assert_not_called()


def test_auto_detection_changes_the_command_catalogue_on_next_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = ChatSettings(router="deterministic", dcs_dir=str(tmp_path), cockpit_commands=True)
    status = {"aircraft": "F-15C", "session": "one"}
    monkeypatch.setattr(command_routing, "bridge_status", lambda _p: dict(status))
    catalogue = MagicMock(
        return_value=[native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis")]
    )
    axis = MagicMock(return_value="sent")
    monkeypatch.setattr(native_commands, "catalogue", catalogue)
    monkeypatch.setattr(native_commands, "execute_axis", axis)
    command_routing.reply(settings, "full throttle", threading.Event())
    status.update(aircraft="F-14B", session="two")
    command_routing.reply(settings, "full throttle", threading.Event())
    assert [c.args[1] for c in catalogue.call_args_list] == ["F-15C", "F-14B"]
    assert [c.kwargs["expected_session"] for c in axis.call_args_list] == ["one", "two"]


@pytest.mark.parametrize("enabled", [False, True])
def test_unified_permission_applies_to_gear_and_other_commands(enabled: bool) -> None:
    settings = ChatSettings(
        cockpit_commands=enabled, allow_commands=not enabled, allow_gear=not enabled
    )
    assert settings.commands_enabled is enabled
    assert settings.gear_enabled is enabled
    assert ChatSettings.model_validate_json(settings.model_dump_json()) == settings


def test_module_dispatch_cancellation_and_unknown_aircraft_fail_closed(tmp_path: Path) -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        module_commands.execute(tmp_path, "F-15C", Gear(state="up"), ChatSettings(), stop, "one")
    stop.clear()
    assert "No command sent" in module_commands.execute(
        tmp_path,
        "Unknown",
        Throttle(setting="idle"),
        ChatSettings(cockpit_commands=True),
        stop,
        "one",
    )
    assert "No command sent" in module_commands._throttle(
        Throttle(setting="idle"), tmp_path, "Unknown", ChatSettings(), stop, "one"
    )
    assert "No command sent" in module_commands._lights(
        Lights(kind="wing", state="on"), tmp_path, "Unknown", ChatSettings(), stop, "one"
    )
    assert "No command sent" in module_commands._mapped_native(
        tmp_path, "Unknown", "flaps.up", ChatSettings(), stop, "one"
    )


@pytest.mark.parametrize(
    ("aircraft", "name"), [("P-51D", "Landing Gear Down"), ("F-14B", "Gears Down")]
)
def test_non_fc3_gear_resolves_only_its_installed_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aircraft: str, name: str
) -> None:
    monkeypatch.setattr(module_commands, "live_session", lambda *_a: "one")
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_a: [native_commands.Binding("GEAR", name, "Systems", "unavailable")],
    )
    executor = MagicMock()
    monkeypatch.setattr(native_commands, "execute", executor)
    assert "unavailable" in module_commands.execute(
        tmp_path,
        aircraft,
        Gear(state="down"),
        ChatSettings(cockpit_commands=True),
        threading.Event(),
        "one",
    )
    executor.assert_not_called()


def test_detection_reports_no_profile_stale_menu_known_and_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "configure" in module_commands.detected_module("")
    assert "fresh" in module_commands.detected_module(str(tmp_path))
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    status = folder / "status.txt"
    status.write_text("protocol=1\naircraft=F-15C\nsession=one\n")
    assert "Module: FC3" in module_commands.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=F-14B\nsession=two\n")
    assert "Module: F-14" in module_commands.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=Other\n")
    assert "unsupported" in module_commands.detected_module(str(tmp_path))
    status.write_text("protocol=1\naircraft=\n")
    assert "waiting for a cockpit" in module_commands.detected_module(str(tmp_path))
    monkeypatch.setattr(module_commands, "bridge_status", MagicMock(side_effect=OSError("busy")))
    assert "unavailable" in module_commands.detected_module(str(tmp_path))
    monkeypatch.setattr(time, "time", lambda: status.stat().st_mtime + 4)
    assert "fresh" in module_commands.detected_module(str(tmp_path))


def test_debug_reports_blocked_checks_without_disabling_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(router="relay", debug_execution=True, cockpit_commands=True))
    worker = MagicMock(side_effect=InvalidInputError("stale hook status"))
    monkeypatch.setattr(chat_backend, "_respond", worker)
    result = chat_backend.respond(store, store.new_chat(), "full throttle", threading.Event())
    assert "[Debug]" in result
    assert "Blocked: stale hook status" in result
    worker.side_effect = InterruptedError("cancelled")
    with pytest.raises(InterruptedError):
        chat_backend.respond(store, "chat", "full throttle", threading.Event())


def test_debug_mode_does_not_grant_command_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path / "chat")
    store.save_settings(
        ChatSettings(
            router="deterministic",
            dcs_dir=str(tmp_path),
            debug_execution=True,
            cockpit_commands=False,
        )
    )
    monkeypatch.setattr(
        command_routing, "bridge_status", lambda _p: {"aircraft": "F-15C", "session": "one"}
    )
    axis = MagicMock()
    monkeypatch.setattr(native_commands, "execute_axis", axis)
    result = chat_backend.respond(store, store.new_chat(), "full throttle", threading.Event())
    assert "[Debug]" in result
    assert "Enable cockpit commands" in result
    axis.assert_not_called()


def test_unified_permission_also_blocks_direct_catalogue_proposals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execute = MagicMock()
    monkeypatch.setattr("dcsctl.adapters.catalog_tools.execute", execute)
    result = command_routing.dispatch(
        ChatSettings(cockpit_commands=False, allow_commands=True, dcs_dir=str(tmp_path)),
        CatalogAction(source="native", identifier="RADAR", interface="bind", label="Radar"),
        threading.Event(),
        "F-15C",
        "one",
    )
    assert "Enable cockpit commands" in result
    execute.assert_not_called()
