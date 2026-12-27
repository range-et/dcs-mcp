# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogue-derived workflows never infer aircraft actions from free conversation."""

import json
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import bios, catalog_tools, chat_backend, credentials, dcs_tools
from dcsctl.adapters import slash_commands as slash
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


@pytest.fixture
def setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ChatStore, list[Tool], MagicMock]:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    store = ChatStore(tmp_path / "chat")
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text("protocol=1\naircraft=F-15C\nsession=one\n")
    tools = [
        Tool(
            "native",
            "d430pnil",
            "bind",
            "Landing Gear Up",
            "Systems",
            unavailable="use gear up or gear down",
        ),
        Tool(
            "native",
            "d431pnil",
            "bind",
            "Landing Gear Down",
            "Systems",
            unavailable="use gear up or gear down",
        ),
        Tool(
            "native",
            "d68pnil",
            "bind",
            "Landing Gear Up/Down",
            "Systems",
            unavailable="use gear up or gear down",
        ),
        Tool("native", "flap", "bind", "Flaps Up", "Flight"),
        Tool(
            "axis",
            "axis_t",
            "axis",
            "Throttle Both",
            "Axis",
            json.dumps({"type": "number", "minimum": -1, "maximum": 1}),
        ),
        Tool("bios", "TEXT", "set_string", "Radio Text", "Radio", json.dumps({"type": "string"})),
        Tool("native", "unknown", "bind", "Unknown Control", "Other", unavailable="device"),
    ]
    monkeypatch.setattr(catalog_tools, "inventory", lambda *_a: tuple(tools))
    executor = MagicMock(return_value="sent")
    monkeypatch.setattr(catalog_tools, "execute", executor)
    slash._pending.clear()
    return store, tools, executor


def run(store: ChatStore, text: str, chat: str = "a") -> str | None:
    return slash.reply(store, chat, text, threading.Event())


def test_gear_prompt_and_direct_command_share_verified_executor(
    setup: tuple[ChatStore, list[Tool], MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, executor = setup
    gear = MagicMock(return_value={"reason": "observed", "confirmed": True})
    monkeypatch.setattr(dcs_tools, "set_gear", gear)
    assert "Landing Gear Up" in str(run(store, "/gear"))
    gear.assert_not_called()
    assert "confirmed=True" in str(run(store, "up"))
    assert "confirmed=True" in str(run(store, "/gear down"))
    run(store, "/gear")
    assert "confirmed=True" in str(run(store, "down"))
    assert [c.args[1] for c in gear.call_args_list] == ["up", "down", "down"]
    assert all(c.kwargs["expected_session"] == "one" for c in gear.call_args_list)
    executor.assert_not_called()


def test_values_numbers_cancel_and_unavailable(
    setup: tuple[ChatStore, list[Tool], MagicMock],
) -> None:
    store, tools, executor = setup
    assert "enter value" in str(run(store, "/throttle"))
    with pytest.raises(InvalidInputError):
        run(store, "banana")
    assert run(store, "0.4") == "sent"
    assert executor.call_args.args[2].value == 0.4
    assert run(store, "/throttle 70%") == "sent"
    assert executor.call_args.args[2].value == pytest.approx(-0.4)
    assert "enter value" in str(run(store, "/throttle"))
    assert run(store, "75%") == "sent"
    assert executor.call_args.args[2].value == pytest.approx(-0.5)
    assert run(store, "/" + dcs_tools.command_id(tools[4]) + " -1") == "sent"
    assert run(store, "/" + dcs_tools.command_id(tools[5]) + " tower") == "sent"
    assert "takes no value" in str(run(store, "/" + dcs_tools.command_id(tools[3]) + " 1"))
    assert "unavailable" in str(run(store, "/unknown"))
    assert "No matching" in str(run(store, "/nonexistent"))
    assert "choose" in str(run(store, "/commands"))
    assert "choose" in str(run(store, "wrong option"))
    assert run(store, "4") == "sent"
    assert "choose" in str(run(store, "/help"))
    assert run(store, "Flaps Up") == "sent"
    run(store, "/help")
    assert run(store, "/cancel") == "Cancelled."
    assert run(store, "up") is None
    assert run(store, "/" + dcs_tools.command_id(tools[3])) == "sent"
    assert run(store, "/" + dcs_tools.command_id(tools[4])) is not None
    assert "choose" not in str(run(store, "/cancel"))


def test_expiry_session_isolation_and_no_phrase_execution(
    setup: tuple[ChatStore, list[Tool], MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, executor = setup
    assert run(store, "flaps copmbat") is None
    assert run(store, "gear up") is None
    run(store, "/gear")
    assert run(store, "up", "another-chat") is None
    monkeypatch.setattr(time, "monotonic", lambda: 999999999999.0)
    assert "expired" in str(run(store, "up"))
    run(store, "/gear")
    path = Path(store.settings().dcs_dir) / "dcsctl/status.txt"
    path.write_text("protocol=1\naircraft=P-51D\nsession=two\n")
    assert "changed" in str(run(store, "up"))
    executor.assert_not_called()


def test_prompt_limit_and_cleanup(setup: tuple[ChatStore, list[Tool], MagicMock]) -> None:
    store, _, _ = setup
    key = (str(store.path.resolve()), "expired")
    slash._pending[key] = slash.Prompt("F-15C", "one", (), 0)
    for index in range(101):
        run(store, "/gear", str(index))
    assert key not in slash._pending
    assert len(slash._pending) == 100


def test_no_profile_cancelled_and_read_commands(
    setup: tuple[ChatStore, list[Tool], MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, _ = setup
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        slash.reply(store, "a", "/gear", stop)
    assert "F-15C" in str(run(store, "/status"))
    monkeypatch.setattr(dcs_tools, "telemetry_fields", lambda *_a: {"fields": ["FUEL"]})
    monkeypatch.setattr(dcs_tools, "observe", lambda *_a: {"state": "observed"})
    assert "FUEL" in str(run(store, "/telemetry fuel"))
    assert "observed" in str(run(store, "/read FUEL"))
    store.save_settings(ChatSettings())
    assert "Configure" in str(run(store, "/gear"))


def test_execute_ignores_a_value_on_a_plain_button(
    setup: tuple[ChatStore, list[Tool], MagicMock],
) -> None:
    # Models often attach "on" or 1 to a button press; the button takes no value.
    store, tools, executor = setup
    dcs_tools.execute(
        store.settings(), dcs_tools.command_id(tools[3]), "on", "F-15C", "one", threading.Event()
    )
    executor.assert_called_once()
    assert executor.call_args.args[2] == tools[3].proposal({})


@pytest.mark.parametrize("failure", ["disabled", "changed", "missing", "cancel", "gear"])
def test_execute_revalidates_permissions_session_and_identity(
    setup: tuple[ChatStore, list[Tool], MagicMock], failure: str
) -> None:
    store, tools, executor = setup
    settings = store.settings()
    tool = tools[3]
    stop = threading.Event()
    session, value = "one", None
    if failure == "disabled":
        settings = settings.model_copy(update={"cockpit_commands": False})
    if failure == "changed":
        session = "other"
    if failure == "missing":
        tools.remove(tool)
    if failure == "cancel":
        stop.set()
    if failure == "gear":  # Legacy settings: commands allowed, landing gear not.
        tool = tools[0]
        settings = settings.model_copy(
            update={"cockpit_commands": None, "allow_commands": True, "allow_gear": False}
        )
    with pytest.raises((InvalidInputError, InterruptedError)):
        dcs_tools.execute(settings, dcs_tools.command_id(tool), value, "F-15C", session, stop)
    executor.assert_not_called()


def test_discovery_freshness_and_read_fields(
    setup: tuple[ChatStore, list[Tool], MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, _ = setup
    root = Path(store.settings().dcs_dir)
    assert dcs_tools.list_commands(root, "gear")["total"] == 3
    for function in (dcs_tools.list_commands, dcs_tools.telemetry_fields):
        with pytest.raises(InvalidInputError):
            function(root, offset=-1)
    with pytest.raises(InvalidInputError):
        dcs_tools.observe(root, [])
    catalog = MagicMock()
    control = MagicMock(identifier="FUEL", description="Fuel level", category="Engine")
    control.outputs = [MagicMock(model_dump=MagicMock(return_value={"type": "integer"}))]
    catalog.controls = [control]
    monkeypatch.setattr(bios, "load_catalog", lambda *_a: catalog)
    assert dcs_tools.telemetry_fields(root, "fuel")["fields"][0]["id"] == "FUEL"
    snapshot = MagicMock(return_value={"state": "observed"})
    monkeypatch.setattr(bios, "snapshot", snapshot)
    assert dcs_tools.observe(root, ["FUEL"])["state"] == "observed"
    path = root / "dcsctl/status.txt"
    path.write_text("protocol=1\naircraft=\nsession=one\n")
    with pytest.raises(InvalidInputError, match="cockpit"):
        dcs_tools.identity(root)
    monkeypatch.setattr(time, "time", lambda: path.stat().st_mtime + 4)
    with pytest.raises(InvalidInputError, match="stale"):
        dcs_tools.identity(root)


def test_credentials_persist_and_environment_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert credentials.load(tmp_path) == ""
    assert credentials.status(tmp_path) == {"configured": False, "source": "missing"}
    credentials.save(tmp_path, "test-local-secret")
    credentials.save(tmp_path, "   ")  # Blank save must preserve existing key.
    assert credentials.load(tmp_path) == "test-local-secret"
    assert credentials.status(tmp_path) == {"configured": True, "source": "saved"}
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-env-secret")
    assert credentials.load(tmp_path) == "test-env-secret"
    assert credentials.status(tmp_path) == {"configured": True, "source": "environment"}
    monkeypatch.delenv("OPENROUTER_API_KEY")
    credentials.clear(tmp_path)
    assert credentials.load(tmp_path) == ""
    (tmp_path / "providers.json").write_text('{"openrouter_api_key":2}')
    with pytest.raises(ValueError, match="provider configuration"):
        credentials.load(tmp_path)


def test_chat_catalogue_route_never_uses_legacy_phrase_parser(
    setup: tuple[ChatStore, list[Tool], MagicMock],
) -> None:
    store, _, executor = setup
    chat = store.new_chat()
    assert "not configured" in chat_backend.respond(store, chat, "flaps copmbat", threading.Event())
    executor.assert_not_called()
    assert "choose" in chat_backend.respond(store, chat, "/gear", threading.Event())
    store.save_settings(store.settings().model_copy(update={"debug_execution": True}))
    assert "[Debug]" in chat_backend.respond(store, chat, "/cancel", threading.Event())
    store.save_settings(store.settings().model_copy(update={"debug_execution": False}))
    (Path(store.settings().dcs_dir) / "dcsctl/status.txt").touch()
    with pytest.raises(InvalidInputError, match="between"):
        chat_backend.respond(store, chat, "/read", threading.Event())


@pytest.mark.parametrize("command", ["/commands flaps", "/help flaps", "/commands Flaps Up"])
def test_browsing_one_control_requires_a_prompt_answer(
    setup: tuple[ChatStore, list[Tool], MagicMock], command: str
) -> None:
    store, _, executor = setup
    assert "Flaps Up" in str(run(store, command))
    executor.assert_not_called()
    assert run(store, "1") == "sent"
    executor.assert_called_once()


def test_bindings_slash_command_works_offline(
    setup: tuple[ChatStore, list[Tool], MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, _ = setup
    # Delete live status.txt to prove /bindings works completely offline.
    (Path(store.settings().dcs_dir) / "dcsctl/status.txt").unlink()
    monkeypatch.setattr(
        dcs_tools,
        "search_bindings",
        lambda _p, query="", aircraft="", *_a: {
            "aircraft": aircraft or "F-14B",
            "count": 1 if query != "none" else 0,
            "controls": (
                [{"label": "Catapult Salute", "category": "Carrier", "bindings": ["LShift+U"]}]
                if query != "none"
                else []
            ),
        },
    )
    out = str(run(store, "/bindings F-14B salute"))
    assert "Catapult Salute" in out
    assert "LShift+U" in out
    assert "no matching" in str(run(store, "/bindings none"))
