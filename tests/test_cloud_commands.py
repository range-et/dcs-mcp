# SPDX-License-Identifier: GPL-3.0-or-later
"""Cloud proposals share the local schema and cannot bypass execution checks."""

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import (
    chat_backend,
    cloud_commands,
    command_dialogue,
    command_routing,
    needle_commands,
)
from dcsctl.adapters import module_commands as mc
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.natural_commands import MODELS, Lights, Throttle


def response(message: Any) -> bytes:
    return json.dumps({"choices": [{"message": message}]}).encode()


def tool(name: Any = "set_throttle", arguments: Any = '{"setting":"maximum"}') -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "arguments": arguments}}


def test_cloud_proposals_and_clarifications() -> None:
    assert cloud_commands.parse(response({"tool_calls": [tool()]})) == Throttle(setting="maximum")
    assert cloud_commands.parse(response({"content": "Which lights?"})) == "Which lights?"
    assert cloud_commands.parse(response({"content": "a" * 9000})) == "a" * 8000
    assert cloud_commands.NoRedirect().redirect_request(None, None, 302, "", None, "") is None


@pytest.mark.parametrize(
    "raw",
    [
        b"x" * 65537,
        b"not json",
        b"null",
        b"{}",
        b'{"choices":[]}',
        response([]),
        response({"tool_calls": None}),
        response({"tool_calls": "invalid"}),
        response({"content": ""}),
        response({"content": "   "}),
        response({"content": 1}),
        response({}),
        response({"tool_calls": [tool(), tool()]}),
        response({"tool_calls": [None]}),
        response({"tool_calls": [{"type": "unknown"}]}),
        response({"tool_calls": [{"type": "function"}]}),
        response({"tool_calls": [tool("unregistered")]}),
        response({"tool_calls": [tool([])]}),
        response({"tool_calls": [tool(arguments={"setting": "maximum"})]}),
        response({"tool_calls": [tool(arguments="broken")]}),
        response({"tool_calls": [tool(arguments='{"setting":"military"}')]}),
        response({"tool_calls": [tool(arguments='{"setting":"maximum","lua":"evil"}')]}),
    ],
)
def test_cloud_invalid_proposals_ask_for_clarification(raw: bytes) -> None:
    assert "No command sent" in str(cloud_commands.parse(raw))


def test_cloud_transport_and_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    opener = MagicMock()
    incoming = opener.open.return_value.__enter__.return_value
    incoming.read.return_value = response({"tool_calls": [tool()]})
    factory = MagicMock(return_value=opener)
    monkeypatch.setattr(urllib.request, "build_opener", factory)
    stop = threading.Event()
    result = cloud_commands.interpret("F-15C", "full throttle", "test/model", "  key  ", stop)
    assert result == Throttle(setting="maximum")
    request = opener.open.call_args.args[0]
    assert request.full_url == "https://openrouter.ai/api/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer key"
    assert request.get_method() == "POST"
    payload = json.loads(request.data)
    assert payload["model"] == "test/model"
    assert payload["messages"][1] == {"role": "user", "content": "full throttle"}
    assert "F-15C" in payload["messages"][0]["content"]
    assert {t["function"]["name"] for t in payload["tools"]} == set(MODELS)
    assert payload["tool_choice"] == "auto"
    assert payload["max_tokens"] == 1024
    assert isinstance(factory.call_args.args[0], cloud_commands.NoRedirect)
    assert opener.open.call_args.kwargs == {"timeout": 45}
    incoming.read.assert_called_once_with(65537)
    factory.reset_mock()
    assert cloud_commands.interpret("F-15C", "hi", "model", "  ", stop) is None
    factory.assert_not_called()
    stop.set()
    with pytest.raises(InterruptedError, match="before cloud"):
        cloud_commands.interpret("F-15C", "hi", "model", "key", stop)
    stop.clear()

    def cancelled(_limit: int) -> bytes:
        stop.set()
        return response({"tool_calls": [tool()]})

    incoming.read.side_effect = cancelled
    with pytest.raises(InterruptedError, match="during cloud"):
        cloud_commands.interpret("F-15C", "hi", "model", "key", stop)


@pytest.mark.parametrize("error", [TimeoutError(), OSError(), urllib.error.URLError("offline")])
def test_cloud_transport_failures_clarify(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    opener = MagicMock()
    opener.open.side_effect = error
    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: opener)
    assert "No command sent" in str(
        cloud_commands.interpret("F-15C", "lights on", "model", "key", threading.Event())
    )


def test_backend_uncertain_needle_cloud_or_missing_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(
        ChatSettings(
            router="needle", backend="openrouter", dcs_dir=str(tmp_path), allow_commands=True
        )
    )
    chat = store.new_chat()
    stop = threading.Event()
    monkeypatch.setattr(chat_backend, "try_reply", lambda *_args: None)
    monkeypatch.setattr(
        command_routing, "bridge_status", lambda _path: {"aircraft": "F-15C", "session": "original"}
    )
    monkeypatch.setattr(
        command_dialogue,
        "bridge_status",
        lambda _path: {"aircraft": "F-15C", "session": "original"},
    )
    monkeypatch.setattr(needle_commands, "recognize", lambda *_args: None)
    cloud = MagicMock(return_value=Lights(kind="unspecified", state="on"))
    monkeypatch.setattr(chat_backend, "cloud_interpret", cloud)
    assert "Which lights" in chat_backend.respond(
        store, chat, "please illuminate the lights", stop, "key"
    )
    cloud.assert_called_once_with(
        "F-15C",
        "please illuminate the lights",
        "openrouter/free",
        "key",
        stop,
        profile=tmp_path,
        history=[],
    )
    cloud.reset_mock()
    assert "control and desired state" in chat_backend.respond(
        store, chat, "please illuminate the lights", stop
    )
    cloud.assert_not_called()
    assert "couldn't resolve that locally" in chat_backend.respond(store, chat, "hello", stop)

    explicit = MagicMock(side_effect=InvalidInputError("unknown exact command"))
    monkeypatch.setattr(chat_backend, "try_reply", explicit)
    assert "Which lights" in chat_backend.respond(store, chat, "toggle the lights", stop, "key")
    store.save_settings(ChatSettings(router="relay", dcs_dir=str(tmp_path)))
    assert "routing changed" in chat_backend.respond(store, chat, "yes", stop, "key")
    with pytest.raises(InvalidInputError, match="unknown exact"):
        chat_backend.respond(store, chat, "toggle the lights", stop, "key")


def test_cloud_proposal_keeps_original_session_and_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = ChatSettings(dcs_dir=str(tmp_path), allow_commands=True)
    monkeypatch.setattr(
        command_routing, "bridge_status", lambda _path: {"aircraft": "F-15C", "session": "before"}
    )
    monkeypatch.setattr(needle_commands, "recognize", lambda *_args: None)
    dispatch = MagicMock(return_value="checked")
    monkeypatch.setattr(mc, "_throttle", dispatch)
    fallback = MagicMock(return_value=Throttle(setting="maximum"))
    stop = threading.Event()
    assert command_routing.reply(settings, "full power", stop, fallback=fallback) == "checked"
    dispatch.assert_called_once_with(
        Throttle(setting="maximum"), tmp_path, "F-15C", settings, stop, "before"
    )
    dispatch.reset_mock()
    settings = settings.model_copy(update={"allow_commands": False})
    assert "Enable cockpit commands" in str(
        command_routing.reply(settings, "full power", stop, fallback=fallback)
    )
    dispatch.assert_not_called()
