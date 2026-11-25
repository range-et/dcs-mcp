# SPDX-License-Identifier: GPL-3.0-or-later
"""Local HTTP interpretation, fallback, and command boundaries without simulator effects."""

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import catalog_tools, command_routing, lfm_commands, needle_commands
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.natural_commands import Airbrake, CatalogAction


def response(name: str = "set_airbrake", args: str = '{"state":"extend"}') -> bytes:
    return json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": args,
                                },
                            }
                        ]
                    }
                }
            ]
        }
    ).encode()


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    opener = MagicMock()
    opener.open.return_value.__enter__.return_value.read.return_value = response()
    factory = MagicMock(return_value=opener)
    monkeypatch.setattr(urllib.request, "build_opener", factory)
    inventory = MagicMock(return_value=())
    monkeypatch.setattr(catalog_tools, "inventory", inventory)
    return SimpleNamespace(opener=opener, factory=factory, inventory=inventory)


def test_local_payload_static_prefix_and_loopback_transport(
    local: SimpleNamespace, tmp_path: Path
) -> None:
    stop = threading.Event()
    for session in ("one", "two"):
        result = lfm_commands.recognize(
            tmp_path,
            "F-15C",
            "please open the speed brake",
            stop,
            {"session": session, "private": "omit"},
        )
        assert result == Airbrake(state="extend")
    requests = [call.args[0] for call in local.opener.open.call_args_list]
    payloads = [json.loads(request.data) for request in requests]
    assert payloads[0]["messages"][0] == payloads[1]["messages"][0]
    assert payloads[0]["tools"] == payloads[1]["tools"]
    assert payloads[0]["messages"][1] != payloads[1]["messages"][1]
    assert "omit" not in requests[0].data.decode()
    assert requests[0].full_url == lfm_commands.ENDPOINT
    assert requests[0].get_header("Authorization") is None
    assert local.factory.call_args.args[0].proxies == {}
    assert local.opener.open.call_args.kwargs["timeout"] == lfm_commands.TIMEOUT
    assert payloads[0]["parallel_tool_calls"] is False
    assert len(payloads[0]["tools"]) == 7


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b"not-json",
        b"x" * 65537,
        b'{"choices":[{"message":{"content":"done"}}]}',
        response("escalate_command", '{"reason":"unclear"}'),
        response("invented"),
        response(args='{"state":"toggle"}'),
        response(args='{"state":"extend","execute":true}'),
    ],
)
def test_no_valid_call_escalates(local: SimpleNamespace, tmp_path: Path, raw: bytes) -> None:
    local.opener.open.return_value.__enter__.return_value.read.return_value = raw
    assert lfm_commands.recognize(tmp_path, "F-15C", "request", threading.Event(), {}) is None


@pytest.mark.parametrize("error", [TimeoutError(), OSError(), urllib.error.URLError("offline")])
def test_unavailable_local_server_escalates(
    local: SimpleNamespace, tmp_path: Path, error: Exception
) -> None:
    local.opener.open.side_effect = error
    assert lfm_commands.recognize(tmp_path, "F-15C", "request", threading.Event(), {}) is None


def test_missing_catalogue_keeps_semantic_tools(local: SimpleNamespace, tmp_path: Path) -> None:
    local.inventory.side_effect = InvalidInputError("definitions unavailable")
    assert lfm_commands.recognize(tmp_path, "F-15C", "request", threading.Event(), {}) == Airbrake(
        state="extend"
    )


def test_installed_tools_resolve_registered_identity(
    local: SimpleNamespace, tmp_path: Path
) -> None:
    tool = catalog_tools.Tool("native", "RADAR", "bind", "Radar On/Off", "Sensors")
    local.inventory.return_value = (tool,)
    local.opener.open.return_value.__enter__.return_value.read.return_value = response(
        tool.name, "{}"
    )
    result = lfm_commands.recognize(tmp_path, "F-15C", "radar", threading.Event(), {})
    assert isinstance(result, CatalogAction)
    assert result.identifier == "RADAR"


@pytest.mark.parametrize("during", [False, True])
def test_cancellation_never_returns_proposal(
    local: SimpleNamespace, tmp_path: Path, during: bool
) -> None:
    stop = threading.Event()
    if during:

        def read(_size: int) -> bytes:
            stop.set()
            return response()

        local.opener.open.return_value.__enter__.return_value.read.side_effect = read
    else:
        stop.set()
    with pytest.raises(InterruptedError):
        lfm_commands.recognize(tmp_path, "F-15C", "request", stop, {})
    if not during:
        local.inventory.assert_not_called()
        local.opener.open.assert_not_called()


@pytest.mark.parametrize("router", ["deterministic", "needle"])
@pytest.mark.parametrize("resolved", [False, True])
def test_lfm_routes_to_shared_dispatch_or_cloud(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resolved: bool,
    router: Literal["deterministic", "needle"],
) -> None:
    settings = ChatSettings(
        router=router, local_interpreter="lfm", dcs_dir=str(tmp_path), allow_commands=True
    )
    monkeypatch.setattr(
        command_routing, "bridge_status", lambda _p: {"aircraft": "F-15C", "session": "one"}
    )
    local = MagicMock(return_value=Airbrake(state="extend") if resolved else None)
    monkeypatch.setattr(lfm_commands, "recognize", local)
    needle = MagicMock(side_effect=AssertionError("Needle is not selected"))
    monkeypatch.setattr(needle_commands, "recognize", needle)
    fallback = MagicMock(return_value=Airbrake(state="extend"))
    dispatch = MagicMock(return_value="validated dispatch")
    monkeypatch.setattr(command_routing, "dispatch", dispatch)
    stop = threading.Event()
    assert (
        command_routing.reply(
            settings, "please open the speed brake", stop, fallback=fallback, full_catalogue=True
        )
        == "validated dispatch"
    )
    assert fallback.call_count == (0 if resolved else 1)
    assert dispatch.call_args.args[-1] == "one"
    needle.assert_not_called()
    local.reset_mock()
    command_routing.reply(settings, "airbrake extend", stop, fallback=fallback)
    local.assert_not_called()
