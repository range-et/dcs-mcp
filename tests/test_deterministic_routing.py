# SPDX-License-Identifier: GPL-3.0-or-later
"""Provider-independent common commands through the real dialogue and dispatch paths."""

import json
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    catalog_tools,
    chat_backend,
    command_dialogue,
    native_commands,
    needle_commands,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.adapters.cloud_commands import interpret
from dcsctl.core.chat import ChatSettings
from dcsctl.core.natural_commands import (
    Airbrake,
    Browse,
    Flaps,
    Gear,
    Intent,
    Lights,
    Throttle,
    recognize_common,
)


@pytest.mark.parametrize(
    ("phrase", "intent"),
    [
        ("  GEAR   UP! ", Gear(state="up")),
        ("lower landing gear.", Gear(state="down")),
        ("navigation lights on", Lights(kind="navigation", state="on")),
        ("switch off nav lights", Lights(kind="navigation", state="off")),
        ("toggle anti-collision lights", Lights(kind="anti_collision", state="toggle")),
        ("set cockpit lights to dim", Lights(kind="cockpit", state="dim")),
        ("all lights on", Lights(kind="unspecified", state="on")),
        ("full throttle", Throttle(setting="maximum")),
        ("set throttle to idle", Throttle(setting="idle")),
        ("afterburner", Throttle(setting="afterburner")),
        ("afterburner off", Throttle(setting="afterburner_off")),
        ("full afterburner", Throttle(setting="full_afterburner")),
        ("extend airbrake", Airbrake(state="extend")),
        ("speed brake in", Airbrake(state="retract")),
        ("flaps up", Flaps(position="up")),
        ("flaps down", Flaps(position="landing")),
        ("show commands", Browse(query="")),
    ],
)
def test_complete_common_phrase(phrase: str, intent: Intent) -> None:
    assert recognize_common(phrase) == intent


@pytest.mark.parametrize(
    "phrase",
    [
        "",
        "gear",
        "gear up?",
        "don't raise landing gear",
        "never gear down",
        "if airborne gear up",
        "gear up and flaps up",
        "gear up; full throttle",
        "explain full throttle",
        "what are navigation lights on for",
        "throttle 150%",
        "mil",
        "set heading 370",
        "radio one two four point five",
        "flaps half",
        "flaps auto",
        "gear up please and full throttle",
    ],
)
def test_partial_ambiguous_or_unsupported_phrase_is_not_a_command(phrase: str) -> None:
    assert recognize_common(phrase) is None


def test_parser_does_not_share_mutable_proposals() -> None:
    first = recognize_common("gear up")
    assert isinstance(first, Gear)
    assert recognize_common("gear up") is not first
    assert recognize_common("gear up") == Gear(state="up")


@pytest.fixture
def route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    profile = tmp_path / "profile"
    folder = profile / "dcsctl"
    folder.mkdir(parents=True)
    (folder / "status.txt").write_text(
        "protocol=1\nsession=one\naircraft=F-15C\npaused=false\nmultiplayer=false\n"
    )
    store = ChatStore(tmp_path / "chat")
    store.save_settings(
        ChatSettings(router="deterministic", dcs_dir=str(profile), allow_commands=True)
    )
    chat = store.new_chat()
    stop = threading.Event()
    local = MagicMock(side_effect=AssertionError("Needle must not run"))
    embed = MagicMock(side_effect=AssertionError("Cactus must not load"))
    cloud = MagicMock(side_effect=AssertionError("Common commands must not use cloud"))
    monkeypatch.setattr(needle_commands, "recognize", local)
    monkeypatch.setattr(catalog_tools, "_embedder", embed)
    monkeypatch.setattr(chat_backend, "cloud_interpret", cloud)
    monkeypatch.setattr(command_dialogue, "_pending", {})
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_args: [
            native_commands.Binding("NAV", "Navigation lights", "Systems"),
            native_commands.Binding("BRAKE", "Airbrake On", "Systems"),
            native_commands.Binding("FLAPS", "Flaps Up", "Systems"),
            native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Axis"),
        ],
    )
    native = MagicMock(return_value="sent; effect unverified")
    axis = MagicMock(return_value="sent; effect unverified")
    monkeypatch.setattr(native_commands, "execute", native)
    monkeypatch.setattr(native_commands, "execute_axis", axis)
    return SimpleNamespace(
        store=store,
        chat=chat,
        stop=stop,
        profile=profile,
        native=native,
        axis=axis,
        local=local,
        embed=embed,
        cloud=cloud,
        turn=lambda text, key="": chat_backend.respond(store, chat, text, stop, key),
    )


@pytest.mark.parametrize("provider", ["none", "needle"])
def test_common_actions_do_not_call_any_model(route: SimpleNamespace, provider: str) -> None:
    route.store.save_settings(
        route.store.settings().model_copy(update={"local_interpreter": provider})
    )
    for phrase in ("full throttle", "throttle idle", "airbrake extend", "flaps up"):
        assert "sent" in route.turn(phrase)
    assert [call.args[3] for call in route.axis.call_args_list] == [-1.0, 1.0]
    assert [call.args[2] for call in route.native.call_args_list] == ["BRAKE", "FLAPS"]
    for call in route.native.call_args_list + route.axis.call_args_list:
        assert call.kwargs["expected_session"] == "one"
    route.local.assert_not_called()
    route.cloud.assert_not_called()
    route.embed.assert_not_called()


def test_model_free_dialogue_preserves_toggle_and_afterburner_review(
    route: SimpleNamespace,
) -> None:
    assert "Which lights" in route.turn("all lights on")
    assert "Toggle navigation" in route.turn("navigation lights")
    route.native.assert_not_called()
    assert "sent" in route.turn("yes")
    route.turn("yes")
    route.native.assert_called_once()
    assert "maximum" in route.turn("afterburner")
    route.axis.assert_not_called()
    route.turn("no")
    route.turn("yes")
    route.axis.assert_not_called()
    route.local.assert_not_called()


@pytest.mark.parametrize("change", ["permission", "session", "router", "cancel"])
def test_model_free_confirmation_rechecks_execution_guards(
    route: SimpleNamespace, change: str
) -> None:
    route.turn("navigation lights on")
    if change == "session":
        status = route.profile / "dcsctl/status.txt"
        status.write_text(status.read_text().replace("session=one", "session=two"))
    elif change == "cancel":
        route.stop.set()
    else:
        updates = {"allow_commands": False} if change == "permission" else {"router": "relay"}
        route.store.save_settings(route.store.settings().model_copy(update=updates))
    if change == "cancel":
        with pytest.raises(InterruptedError):
            route.turn("yes")
    else:
        assert "sent" in route.turn("yes") or change == "permission"
    route.native.assert_not_called()


def test_cloud_command_works_without_local_inference(route: SimpleNamespace) -> None:
    route.store.save_settings(route.store.settings().model_copy(update={"backend": "openrouter"}))
    route.cloud.side_effect = None
    route.cloud.return_value = Airbrake(state="extend")
    assert "sent" in route.turn("please open the speed brake", "test-key")
    route.cloud.assert_called_once()
    assert route.cloud.call_args.args[:2] == ("F-15C", "please open the speed brake")
    route.native.assert_called_once()
    route.local.assert_not_called()


def test_cloud_catalogue_never_loads_cactus(
    route: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    control = catalog_tools.Tool("native", "RADAR", "bind", "Radar On/Off", "Sensors")
    monkeypatch.setattr(catalog_tools, "inventory", lambda *_args: (control,))
    monkeypatch.setattr(chat_backend, "cloud_interpret", interpret)
    wire = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": control.name,
                                "arguments": "{}",
                            },
                        }
                    ]
                }
            }
        ]
    }
    opener = MagicMock()
    opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(wire).encode()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: opener)
    route.store.save_settings(route.store.settings().model_copy(update={"backend": "openrouter"}))
    assert "Radar On/Off" in route.turn("turn on the radar", "test-key")
    route.native.assert_not_called()
    route.embed.assert_not_called()
    route.local.assert_not_called()


def test_no_provider_and_missing_profile_clarify_without_dispatch(route: SimpleNamespace) -> None:
    assert "No command sent" in route.turn("adjust the radar")
    route.store.save_settings(ChatSettings(router="deterministic"))
    assert "Configure" in route.turn("full throttle")
    route.native.assert_not_called()
    route.axis.assert_not_called()


def test_legacy_settings_keep_provider_and_permissions(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    with store.connect() as db:
        db.execute(
            "INSERT INTO settings VALUES(1, ?)", ('{"router":"needle","allow_commands":false}',)
        )
    restored = store.settings()
    assert restored.uses_needle
    assert not restored.allow_commands
    assert not restored.allow_gear
    updated = restored.model_copy(update={"router": "deterministic", "local_interpreter": "none"})
    store.save_settings(updated)
    assert not store.settings().uses_needle


@pytest.mark.parametrize(
    "changes", [{"allow_commands": False}, {"router": "relay"}, {"dcs_dir": "another-profile"}]
)
def test_settings_changed_during_cloud_inference_cannot_dispatch(
    route: SimpleNamespace, changes: dict[str, object]
) -> None:
    route.store.save_settings(route.store.settings().model_copy(update={"backend": "openrouter"}))

    def interpret_changed(*_args: object, **_kwargs: object) -> Airbrake:
        route.store.save_settings(route.store.settings().model_copy(update=changes))
        return Airbrake(state="extend")

    route.cloud.side_effect = interpret_changed
    assert "settings changed" in route.turn("please open the speed brake", "test-key")
    route.native.assert_not_called()


def test_explicit_optional_needle_provider_preserves_fallback(route: SimpleNamespace) -> None:
    route.store.save_settings(
        route.store.settings().model_copy(update={"local_interpreter": "needle"})
    )
    route.local.side_effect = None
    route.local.return_value = Airbrake(state="extend")
    assert "sent" in route.turn("please open the speed brake")
    route.local.assert_called_once_with("F-15C", "please open the speed brake")
    route.cloud.assert_not_called()
