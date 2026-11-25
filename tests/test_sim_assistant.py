# SPDX-License-Identifier: GPL-3.0-or-later
"""Grounded observation tool loop and protocol smoke checks, with no cockpit writes."""

import json
import sys
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dcsctl.adapters import dcs_tools, mcp_server, slash_commands
from dcsctl.adapters import sim_assistant as agent
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings


def invocation(name: str, arguments: Any) -> dict[str, Any]:
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "call1",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }


def test_cloud_discovers_and_reads_before_answering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    store.append(chat, "user", "fuel?")
    responses = iter(
        [
            invocation("search_telemetry", {"query": "fuel"}),
            invocation("read_telemetry", {"identifiers": ["FUEL"]}),
            {"content": "Fuel observed: 12."},
        ]
    )
    complete = MagicMock(side_effect=lambda *_a: next(responses))
    monkeypatch.setattr(agent, "_complete", complete)
    monkeypatch.setattr(dcs_tools, "telemetry_fields", lambda *_a: {"fields": [{"id": "FUEL"}]})
    monkeypatch.setattr(dcs_tools, "observe", lambda *_a: {"fields": {"FUEL": {"value": 12}}})
    assert agent.reply(store, chat, "fuel?", "test-key", threading.Event()) == "Fuel observed: 12."
    messages = complete.call_args.args[2]
    assert [m["role"] for m in messages] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "tool",
    ]
    assert "12" in messages[-1]["content"]
    assert any(t["function"]["name"] == "execute_command" for t in agent.schemas())


@pytest.mark.parametrize(
    "response",
    [{"content": None}, {"tool_calls": [1, 2]}, {"tool_calls": [1]}, {"tool_calls": "bad"}],
)
def test_bad_cloud_output_does_not_execute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response: dict[str, Any]
) -> None:
    store = ChatStore(tmp_path)
    monkeypatch.setattr(agent, "_complete", lambda *_a: response)
    assert agent.reply(store, store.new_chat(), "hello", "test", threading.Event())


def test_tool_failures_limits_and_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    chat = store.new_chat()
    stop = threading.Event()
    assert "not configured" in agent.reply(store, chat, "fuel", "", stop)
    monkeypatch.setattr(agent, "_complete", lambda *_a: invocation("unknown", {}))
    assert "limit" in agent.reply(store, chat, "fuel", "test", stop)
    monkeypatch.setattr(agent, "_complete", lambda *_a: invocation("unknown", []))
    assert "limit" in agent.reply(store, chat, "fuel", "test", stop)
    stop.set()
    with pytest.raises(InterruptedError):
        agent.reply(store, chat, "fuel", "test", stop)
    stop.clear()

    def cancel(*_a: Any) -> dict[str, Any]:
        stop.set()
        return {"content": "ignored"}

    monkeypatch.setattr(agent, "_complete", cancel)
    with pytest.raises(InterruptedError):
        agent.reply(store, chat, "fuel", "test", stop)


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("search_commands", {"query": "gear"}),
        ("search_telemetry", {"query": "fuel", "offset": 0}),
        ("read_telemetry", {"identifiers": ["FUEL"]}),
        ("simulator_status", {}),
    ],
)
def test_read_tool_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, arguments: dict[str, Any]
) -> None:
    for target in ("identity", "list_commands", "telemetry_fields", "observe"):
        monkeypatch.setattr(dcs_tools, target, lambda *_a: {"observed": True})
    assert agent.call(tmp_path, name, arguments) == {"observed": True}


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("search_commands", {"query": 1}),
        ("search_telemetry", {"query": "fuel", "offset": True}),
        ("read_telemetry", {"identifiers": "FUEL"}),
        ("read_telemetry", {"identifiers": [1]}),
        ("execute_command", {}),
        ("simulator_status", {"extra": 1}),
    ],
)
def test_read_tools_refuse_unknown_arguments(
    tmp_path: Path, name: str, arguments: dict[str, Any]
) -> None:
    with pytest.raises(ValueError, match=r"Search|identifiers|Unknown"):
        agent.call(tmp_path, name, arguments)


@pytest.mark.parametrize(
    "raw",
    [
        b"x" * 131073,
        b'{"choices":[{"message":42}]}',
        b'{"choices":[{"message":{"content":"hello"}}]}',
    ],
)
def test_provider_transport(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: bytes) -> None:
    response = MagicMock()
    response.read.return_value = raw
    response.__enter__.return_value = response
    opener = MagicMock()
    opener.open.return_value = response
    monkeypatch.setattr("urllib.request.build_opener", lambda *_a: opener)
    if b"hello" in raw:
        assert agent._complete("model", "test", []) == {"content": "hello"}
    else:
        with pytest.raises(ValueError, match=r"response|message"):
            agent._complete("model", "test", [])
    request = opener.open.call_args.args[0]
    assert request.full_url == "https://openrouter.ai/api/v1/chat/completions"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_mcp_stdio_handshake_and_tools(tmp_path: Path) -> None:
    store = ChatStore(tmp_path / "chat")
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path)))
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text("protocol=1\naircraft=F-15C\nsession=one\n")
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "dcsctl.adapters.mcp_server", "--home", str(tmp_path / "chat")],
    )
    # The SDK default captures stderr at import; repeated pytest runs close that stream.
    async with (
        stdio_client(parameters, errlog=sys.stderr) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        result = await session.list_tools()
        assert {t.name for t in result.tools} == {
            "simulator_status",
            "search_commands",
            "search_telemetry",
            "read_telemetry",
            "execute_command",
            "command_prompt",
            "mission_start",
            "mission_stop",
            "mission_pause",
            "flight_observe",
            "mission_briefing",
            "observe_after",
            "flight_step",
        }
        response = await session.call_tool("simulator_status")
        assert not response.isError
        blocked = await session.call_tool(
            "execute_command", {"command_id": "x", "aircraft": "F-15C", "session": "one"}
        )
        assert blocked.isError


@pytest.mark.anyio
async def test_mcp_tools_share_the_chat_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    server = mcp_server.create_server(store)
    for target in ("identity", "list_commands", "telemetry_fields", "observe"):
        monkeypatch.setattr(dcs_tools, target, lambda *_a: {"observed": "true"})
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a: "sent")
    monkeypatch.setattr(slash_commands, "reply", lambda *_a: "choose an option")
    cases: list[tuple[str, dict[str, Any]]] = [
        ("simulator_status", {}),
        ("search_commands", {}),
        ("search_telemetry", {}),
        ("read_telemetry", {"identifiers": ["FUEL"]}),
        ("execute_command", {"command_id": "a", "aircraft": "a", "session": "a"}),
        ("command_prompt", {"text": "/gear", "conversation_id": "a"}),
    ]
    for name, args in cases:
        assert await server.call_tool(name, args)
    monkeypatch.setattr(slash_commands, "reply", lambda *_a: None)
    assert await server.call_tool("command_prompt", {"text": "hi", "conversation_id": "a"})


@pytest.mark.parametrize("profile", [False, True])
def test_mcp_entrypoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: bool) -> None:
    argv = ["dcs-mcp", "--home", str(tmp_path)]
    if profile:
        argv += ["--dcs-dir", str(tmp_path / "DCS")]
    monkeypatch.setattr(sys, "argv", argv)
    server = MagicMock()
    monkeypatch.setattr(mcp_server, "create_server", lambda *_a: server)
    mcp_server.main()
    server.run.assert_called_once_with(transport="stdio")


@pytest.mark.parametrize("outcome", ["sent", "uncertain", "changed", "undiscovered"])
def test_language_actions_require_current_catalogue_and_never_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    store = ChatStore(tmp_path)
    responses = iter(
        [
            invocation("search_commands", {"query": "gear"}),
            invocation("execute_command", {"command_id": "gear", "value": None}),
            {"content": "Need clarification."},
        ]
    )

    def complete(*_a: Any) -> dict[str, Any]:
        response = next(responses)
        if (
            outcome == "changed"
            and response.get("tool_calls", [{}])[0].get("function", {}).get("name")
            == "execute_command"
        ):
            store.save_settings(ChatSettings(cockpit_commands=False))
        return response

    monkeypatch.setattr(agent, "_complete", complete)
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-15C",
            "session": "one",
            "commands": [
                {"id": "gear", "unavailable": "missing" if outcome == "undiscovered" else ""}
            ],
        },
    )
    execute = MagicMock(return_value="sent")
    if outcome == "uncertain":
        execute.side_effect = OSError("acknowledgement timeout")
    monkeypatch.setattr(dcs_tools, "execute", execute)
    result = agent.reply(store, store.new_chat(), "lower gear", "test", threading.Event())
    if outcome == "sent":
        assert result == "sent"
    elif outcome == "uncertain":
        assert "No automatic retry" in result
    else:
        assert result == "Need clarification."
    assert execute.call_count == int(outcome in ("sent", "uncertain"))


@pytest.mark.parametrize("failure", ["escalate", "network"])
@pytest.mark.parametrize("key", ["", "test-key"])
def test_local_model_escalates_to_configured_cloud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str, key: str
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(local_interpreter="lfm"))
    calls: list[bool] = []

    def complete(_model: str, _key: str, _messages: Any, local: bool) -> dict[str, Any]:
        calls.append(local)
        if local:
            if failure == "network":
                raise OSError("offline")
            return invocation("escalate", {"reason": "need stronger model"})
        return {"content": "Cloud answered."}

    monkeypatch.setattr(agent, "_complete", complete)
    result = agent.reply(store, store.new_chat(), "help", key, threading.Event())
    if key:
        assert result == "Cloud answered."
        assert calls == [True, False]
    else:
        assert "Settings" in result or "saved key" in result
        assert calls == [True]


def test_cloud_escalation_requests_clarification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    monkeypatch.setattr(
        agent, "_complete", lambda *_a: invocation("escalate", {"reason": "unclear"})
    )
    assert "choose" in agent.reply(store, store.new_chat(), "help", "test", threading.Event())


def test_local_transport_never_sends_cloud_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"name": "search_commands", "arguments": {"query": "gear"}}
                        )
                    }
                }
            ]
        }
    ).encode()
    opener = MagicMock()
    opener.open.return_value = response
    monkeypatch.setattr("urllib.request.build_opener", lambda *_a: opener)
    result = agent._complete("cloud-model", "secret", [], True)
    assert result["tool_calls"][0]["function"]["name"] == "search_commands"
    request = opener.open.call_args.args[0]
    assert request.full_url.startswith("http://127.0.0.1:8001/")
    assert not request.has_header("Authorization")
    payload = json.loads(request.data)
    assert "tools" not in payload
    assert payload["response_format"]["schema"]["oneOf"]
    bad: Any
    for bad in ([], {"name": "answer"}):
        response.read.return_value = json.dumps(
            {"choices": [{"message": {"content": json.dumps(bad)}}]}
        ).encode()
        with pytest.raises(ValueError, match="Invalid local"):
            agent._complete("cloud-model", "secret", [], True)


def test_local_tool_history_and_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    messages = [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "gear down"},
        invocation("search_commands", {"query": "gear"}),
        {"role": "tool", "content": "No matching controls"},
    ]
    payload = agent._local_payload(messages)
    assert payload["messages"][-1]["content"] == "Tool result: No matching controls"
    assert payload["messages"][1] == messages[1]
    assert "search_commands" in payload["messages"][2]["content"]
    assert len(payload["response_format"]["schema"]["oneOf"]) == len(agent.schemas())
    store = ChatStore(tmp_path)
    monkeypatch.setattr(agent, "_complete", lambda *_a: invocation("answer", {"message": "Hello"}))
    assert agent.reply(store, store.new_chat(), "hello", "key", threading.Event()) == "Hello"
    for value in (None, ""):
        monkeypatch.setattr(
            agent, "_complete", lambda *_a, value=value: invocation("answer", {"message": value})
        )
        assert "limit" in agent.reply(store, store.new_chat(), "hello", "key", threading.Event())
