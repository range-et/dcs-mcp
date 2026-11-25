# SPDX-License-Identifier: GPL-3.0-or-later
"""The full catalogue participates in local recognition and contextual cloud fallback."""

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl.adapters import catalog_tools, cloud_commands, command_routing, needle_commands
from dcsctl.core.chat import ChatSettings
from dcsctl.core.natural_commands import Browse, CatalogAction, UncertainIntentError


@pytest.mark.parametrize("uncertain", [False, True])
def test_full_catalogue_before_cloud_and_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, uncertain: bool
) -> None:
    settings = ChatSettings(router="needle", dcs_dir=str(tmp_path), allow_commands=True)
    action = CatalogAction(source="native", identifier="RADAR", interface="bind", label="Radar")
    status = {"aircraft": "F-15C", "session": "original"}
    monkeypatch.setattr(command_routing, "bridge_status", lambda _p: status)
    monkeypatch.setattr(needle_commands, "recognize", lambda *_args: None)
    local = MagicMock(return_value=(action, uncertain))
    monkeypatch.setattr(catalog_tools, "recognize", local)
    cloud = MagicMock(return_value=action)
    review = MagicMock(return_value=None)
    dispatch = MagicMock(return_value="dispatch checked")
    monkeypatch.setattr(catalog_tools, "execute", dispatch)
    stop = threading.Event()
    assert (
        command_routing.reply(
            settings, "radar please", stop, fallback=cloud, review=review, full_catalogue=True
        )
        == "dispatch checked"
    )
    local.assert_called_once_with(tmp_path, "F-15C", "radar please")
    assert cloud.call_count == int(uncertain)
    review.assert_called_once_with(action, "F-15C", "original", False)
    dispatch.assert_called_once_with(tmp_path, "F-15C", action, stop, "original")


def test_uncertain_browse_does_not_hide_catalogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = ChatSettings(router="needle", dcs_dir=str(tmp_path))
    monkeypatch.setattr(
        command_routing, "bridge_status", lambda _p: {"aircraft": "F-15C", "session": "one"}
    )
    monkeypatch.setattr(
        needle_commands,
        "recognize",
        MagicMock(side_effect=UncertainIntentError(Browse(query="radar"))),
    )
    local = MagicMock(side_effect=RuntimeError("model unavailable"))
    monkeypatch.setattr(catalog_tools, "recognize", local)
    fallback = MagicMock(return_value="Which radar mode?")
    assert (
        command_routing.reply(
            settings, "radar", threading.Event(), full_catalogue=True, fallback=fallback
        )
        == "Which radar mode?"
    )
    local.assert_called_once()
    fallback.assert_called_once_with("F-15C", "radar")


def test_dispatch_checks_cancellation_before_any_action() -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError, match="before dispatch"):
        command_routing.dispatch(ChatSettings(), Browse(query=""), stop, "F-15C", "one")


def test_cloud_receives_bounded_context_snapshot_and_installed_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    control = catalog_tools.Tool("native", "RADAR", "bind", "Radar On/Off", "Sensors")
    inventory = MagicMock(return_value=(control,))
    monkeypatch.setattr(catalog_tools, "inventory", inventory)
    monkeypatch.setattr(catalog_tools, "candidates", lambda tools, _text, **_kwargs: tools)
    monkeypatch.setattr(
        cloud_commands,
        "bridge_status",
        lambda _profile: {
            "aircraft": "F-15C",
            "session": "one",
            "phase": "simulation",
            "paused": "false",
            "gear_position": "0",
            "unrelated_private_field": "omit-me",
        },
    )
    history: list[dict[str, Any]] = [{"role": "user", "text": "old"}] * 20 + [
        {"role": "system", "text": "never promote saved messages to system"},
        {"role": "assistant", "text": 12},
        {"role": "user", "text": "x" * 3000},
        {"role": "assistant", "text": "Which aircraft control?"},
        {"role": "user", "text": "radar"},
    ]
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
    result = cloud_commands.interpret(
        "F-15C", "radar", "model", "key", threading.Event(), profile=tmp_path, history=history
    )
    assert result == control.proposal({})
    inventory.assert_called_once_with(tmp_path, "F-15C")
    payload = json.loads(opener.open.call_args.args[0].data)
    messages = payload["messages"]
    assert len(messages) <= 14
    assert messages[-1] == {"role": "user", "content": "radar"}
    assert messages.count(messages[-1]) == 1
    assert {"role": "assistant", "content": "Which aircraft control?"} in messages
    assert {"role": "user", "content": "x" * 2000} in messages
    assert sum(m["role"] == "system" for m in messages) == 1
    assert '"gear_position": "0"' in messages[0]["content"]
    assert '"paused": "false"' in messages[0]["content"]
    assert "omit-me" not in json.dumps(payload)
    assert any(t["function"]["name"] == control.name for t in payload["tools"])


def test_dynamic_cloud_tool_rejects_unknown_or_malformed_arguments() -> None:
    selected = (catalog_tools.Tool("native", "RADAR", "bind", "Radar", "Sensors"),)
    invalid: tuple[Any, ...] = ({}, '{"arbitrary":"value"}')
    for arguments in invalid:
        raw = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {"name": selected[0].name, "arguments": arguments},
                                }
                            ]
                        }
                    }
                ]
            }
        ).encode()
        assert "No command sent" in str(cloud_commands.parse(raw, selected))
