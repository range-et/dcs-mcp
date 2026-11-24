# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogue dispatch boundaries with synthetic aircraft definitions."""

import threading
from pathlib import Path
from typing import Any

import pytest

from dcsctl.adapters import bios, catalog_actions, native_commands
from dcsctl.adapters import command_chat as chat
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[ChatSettings, list[Any]]:
    controls = (
        BiosControl(
            identifier="LIGHT",
            module="P-51D",
            category="Lights",
            description="Cockpit light",
            outputs=(),
            inputs=(BiosInput(interface="set_state", max_value=9),),
        ),
        BiosControl(
            identifier="BUTTON",
            module="P-51D",
            category="Buttons",
            description="Test button",
            outputs=(),
            inputs=(BiosInput(interface="set_state", max_value=1),),
        ),
    )
    catalog = BiosCatalog(
        aircraft="P-51D", modules=("P-51D",), controls=controls, definition_hashes={}
    )
    calls: list[Any] = []
    monkeypatch.setattr(bios, "load_catalog", lambda *_: catalog)
    monkeypatch.setattr(chat, "bridge_status", lambda _: {"aircraft": "P-51D"})
    monkeypatch.setattr(chat, "live_session", lambda *_: "flight-one")

    def execute(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append((args, kwargs))
        return {
            "verification": "fresh control position only; aircraft effect unverified",
            "release_sent": False,
        }

    monkeypatch.setattr(catalog_actions, "execute", execute)
    return ChatSettings(dcs_dir=str(tmp_path), allow_commands=True), calls


@pytest.mark.parametrize(
    ("text", "identifier", "interface", "value"),
    [
        ("set cockpit light to 7", "LIGHT", "set_state", "7"),
        ("press BUTTON", "BUTTON", "press", "1"),
        ("toggle LIGHT", "LIGHT", "action", "TOGGLE"),
        ("increase LIGHT", "LIGHT", "fixed_step", "INC"),
        ("decrease LIGHT", "LIGHT", "fixed_step", "DEC"),
        ("command LIGHT variable_step -5", "LIGHT", "variable_step", "-5"),
    ],
)
def test_grounded_syntax_binds_session(
    env: tuple[ChatSettings, list[Any]], text: str, identifier: str, interface: str, value: str
) -> None:
    settings, calls = env
    assert "effect unverified" in str(chat.try_reply(settings, text, threading.Event()))
    args, kwargs = calls[0]
    assert args[2:5] == (identifier, interface, value)
    assert kwargs["expected_session"] == "flight-one"


def test_unknown_ambiguous_and_compound_never_send(env: tuple[ChatSettings, list[Any]]) -> None:
    settings, calls = env
    for text in ("set unknown to 1", "press LIGHT; quit"):
        with pytest.raises(InvalidInputError):
            chat.try_reply(settings, text, threading.Event())
    assert chat.try_reply(settings, "Explain how flaps work", threading.Event()) is None
    assert chat.try_reply(settings, "do you know the landing checklist?", threading.Event()) is None
    assert chat.try_reply(settings, "set LIGHT to 1 and press BUTTON", threading.Event()) is None
    assert not calls


def test_disabled_cancelled_and_listing_send_nothing(env: tuple[ChatSettings, list[Any]]) -> None:
    settings, calls = env
    assert "disabled" in str(
        chat.try_reply(
            settings.model_copy(update={"allow_commands": False}),
            "set LIGHT to 1",
            threading.Event(),
        )
    )
    stopped = threading.Event()
    stopped.set()
    with pytest.raises(InterruptedError, match="cancelled before dispatch"):
        chat.try_reply(settings, "press BUTTON", stopped)
    assert "LIGHT" in str(chat.try_reply(settings, "commands P-51D light", threading.Event()))
    assert not calls
    with pytest.raises(InvalidInputError, match="profile"):
        chat.try_reply(ChatSettings(), "commands", threading.Event())
    assert "matching commands" in str(chat.try_reply(settings, "commands light", threading.Event()))


def test_fc3_and_jester_route_only_catalogue_entries(
    env: tuple[ChatSettings, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, _calls = env
    native = native_commands
    sent: list[Any] = []
    monkeypatch.setattr(chat, "bridge_status", lambda _: {"aircraft": "F-15C"})
    monkeypatch.setattr(
        native, "catalogue", lambda *_: [native.Binding("d11", "Synthetic flap", "Systems")]
    )

    def send(*a: Any, **k: Any) -> str:
        sent.append((a, k))
        return "sent unverified"

    monkeypatch.setattr(native, "execute", send)
    assert chat.try_reply(settings, "do Synthetic flap", threading.Event()) == "sent unverified"
    assert sent[0][0][2] == "d11"
    with pytest.raises(InvalidInputError):
        chat.try_reply(settings, "do unknown", threading.Event())
    assert chat.try_reply(settings, "gear up", threading.Event()) is None
    assert "Synthetic flap" in chat.listing(Path(settings.dcs_dir), "F-15C")
    monkeypatch.setattr(chat, "bridge_status", lambda _: {"aircraft": "F-14B"})
    monkeypatch.setattr(
        native, "jester_catalogue", lambda _: [native.Binding("10010", "Jester silent", "Jester")]
    )
    monkeypatch.setattr(native, "execute_jester", send)
    assert (
        chat.try_reply(settings, "jester Jester silent 1", threading.Event()) == "sent unverified"
    )
    assert sent[-1][0][2:4] == ("10010", 1.0)
    for text in ("jester silently", "jester unknown 1"):
        with pytest.raises(InvalidInputError):
            chat.try_reply(settings, text, threading.Event())
    assert "jester silent" in chat.listing(Path(settings.dcs_dir), "F-14B")


def test_fc3_gear_preserves_expected_session(
    env: tuple[ChatSettings, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, _ = env
    settings = settings.model_copy(update={"router": "deterministic"})
    monkeypatch.setattr(chat, "bridge_status", lambda _: {"aircraft": "Su-27"})
    sent: list[Any] = []

    def send(*a: Any, **k: Any) -> dict[str, Any]:
        sent.append(k)
        return {"reason": "verified", "confirmed": True}

    monkeypatch.setattr(chat, "set_gear", send)
    assert "verified" in str(chat.try_reply(settings, "gear down", threading.Event()))
    assert sent[0]["aircraft"] == "Su-27"
    assert sent[0]["expected_session"] == "flight-one"


def test_axis_routes_exact_names_with_session(
    env: tuple[ChatSettings, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, _ = env
    sent: list[Any] = []
    monkeypatch.setattr(
        native_commands,
        "catalogue",
        lambda *_: [native_commands.Binding("axis_a2004cdnil", "Throttle Both", "Flight")],
    )

    def send(*a: Any, **k: Any) -> str:
        sent.append((a, k))
        return "axis sent"

    monkeypatch.setattr(native_commands, "execute_axis", send)
    assert chat.try_reply(settings, "axis Throttle Both -0.5", threading.Event()) == "axis sent"
    assert sent[0][0][2:4] == ("axis_a2004cdnil", -0.5)
    assert sent[0][1]["expected_session"] == "flight-one"
    assert chat.try_reply(settings, "axis axis_a2004cdnil -0.5", threading.Event()) == "axis sent"
    assert "axis Throttle Both <value -1..1>" in chat.listing(Path(settings.dcs_dir), "P-51D")
    for text in ("axis unknown 0", "axis Throttle Both neutral", "axis"):
        with pytest.raises(InvalidInputError):
            chat.try_reply(settings, text, threading.Event())
    assert len(sent) == 2


def test_unsupported_aircraft_and_unmapped_phrase(env: tuple[ChatSettings, list[Any]]) -> None:
    settings, calls = env
    with pytest.raises(InvalidInputError, match="Select"):
        chat.listing(Path(settings.dcs_dir), "unknown")
    with pytest.raises(InvalidInputError, match="reviewed mapping"):
        chat.try_reply(
            settings.model_copy(update={"router": "needle"}), "gear down", threading.Event()
        )
    assert chat._bios_request((), "nonsense") is None
    assert not calls


def test_listing_excludes_output_only_controls_and_release_wording(
    env: tuple[ChatSettings, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, _ = env
    control = BiosControl(
        identifier="LAMP",
        module="P-51D",
        category="Lights",
        description="Lamp",
        inputs=(),
        outputs=(),
    )
    catalog = BiosCatalog(
        aircraft="P-51D", modules=("P-51D",), controls=(control,), definition_hashes={}
    )
    monkeypatch.setattr(bios, "load_catalog", lambda *_: catalog)
    assert "LAMP" not in chat.listing(Path(settings.dcs_dir), "P-51D")
    assert chat.try_reply(settings, "   ", threading.Event()) is None
