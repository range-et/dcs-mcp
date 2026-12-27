# SPDX-License-Identifier: GPL-3.0-or-later
"""Harness-precomputed request context, catalogue ranking and live target spawning."""

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from dcsctl.adapters import dcs_runtime, dcs_tools, tactical
from dcsctl.adapters import sim_assistant as agent
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.errors import DcsctlError, InvalidInputError

ROWS = [
    {"id": "c1", "label": "Target Lock", "category": "Sensors", "interface": "bind"},
    {"id": "c2", "label": "Gone", "category": "X", "interface": "bind", "unavailable": "missing"},
]


def _names(tools: list[dict[str, Any]]) -> list[str]:
    return [t["function"]["name"] for t in tools]


def test_request_context_names_the_aircraft_and_its_matching_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    assert agent._request_context(store.settings(), "lock", {}) == (agent.SYSTEM, agent.schemas())
    store.save_settings(store.settings().model_copy(update={"dcs_dir": str(tmp_path)}))
    settings = store.settings()

    def listed(aircraft: str, session: str, rows: list[dict[str, Any]]) -> None:
        monkeypatch.setattr(
            dcs_tools,
            "list_commands",
            lambda _p, _q: {"aircraft": aircraft, "session": session, "commands": rows},
        )

    # An F-15C pilot gets its live commands pre-discovered and never the F-14 Jester tool.
    listed("F-15C", "s1", ROWS)
    found: dict[str, Any] = {}
    system, tools = agent._request_context(settings, "lock him up", found)
    assert "Live aircraft: F-15C" in system
    assert "- c1: Target Lock [Sensors]" in system
    assert "Gone" not in system
    assert found == {"c1": ("F-15C", "s1", "Target Lock", "bind")}
    assert "command_jester" not in _names(tools)
    assert "spawn_aircraft" in _names(tools)

    # The F-14 keeps Jester; no match points the model at a wider search.
    listed("F-14B", "s1", [])
    system, tools = agent._request_context(settings, "lock him up", {})
    assert "command_jester" in _names(tools)
    assert "search_commands" in system

    # Matching workflow controls are merged ahead of ranked commands without duplicates.
    listed("F-16C_50", "s1", ROWS)
    monkeypatch.setattr(
        dcs_tools,
        "get_workflow",
        lambda _p, _q, _a: {
            "title": "F-16C Lock",
            "summary": "Press TMS Up to lock.",
            "commands": [
                {
                    "id": "w1",
                    "label": "Target Management Switch - Up",
                    "interface": "bind",
                    "unavailable": "",
                },
                {"id": "c1", "label": "Target Lock", "interface": "bind", "unavailable": ""},
                {"id": "w2", "label": "Skip", "interface": "bind", "unavailable": "missing"},
            ],
        },
    )
    found = {}
    system, tools = agent._request_context(settings, "lock up the guy in front of me", found)
    assert "Relevant procedure (F-16C Lock): Press TMS Up to lock." in system
    assert "- w1: Target Management Switch - Up [workflow]" in system
    assert "Skip" not in system
    assert found == {
        "w1": ("F-16C_50", "s1", "Target Management Switch - Up", "bind"),
        "c1": ("F-16C_50", "s1", "Target Lock", "bind"),
    }

    # Unmatched workflow errors degrade cleanly to list_commands alone.
    monkeypatch.setattr(
        dcs_tools,
        "get_workflow",
        lambda _p, _q, _a: (_ for _ in ()).throw(InvalidInputError("none")),
    )
    found = {}
    system, _tools = agent._request_context(settings, "unknown phrase", found)
    assert "Relevant procedure" not in system
    assert found == {"c1": ("F-16C_50", "s1", "Target Lock", "bind")}

    # Offline catalogues are shown to no one as executable.
    listed("F-15C", "offline", ROWS)
    found = {}
    assert "Target Lock" not in agent._request_context(settings, "lock", found)[0]
    assert found == {}

    def boom(_p: Path, _q: str) -> dict[str, Any]:
        raise OSError("no cockpit")

    monkeypatch.setattr(dcs_tools, "list_commands", boom)
    assert agent._request_context(settings, "lock", {}) == (agent.SYSTEM, agent.schemas())


def test_rank_commands_prefers_rare_words_and_keeps_shared_ones() -> None:
    tools = [
        SimpleNamespace(label="Volume up", category="Radio"),
        SimpleNamespace(label="Target Lock", category="Sensors"),
        SimpleNamespace(label="View up", category="View"),
    ]
    assert [t.label for t in dcs_tools.rank_commands(tools, "lock him up")][:1] == ["Target Lock"]
    # A word every command shares still selects them all instead of none.
    assert dcs_tools.rank_commands(tools[1:2], "target") == tools[1:2]
    assert dcs_tools.rank_commands(tools, "a") == tools


def test_spawn_aircraft_sends_one_bounded_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(InvalidInputError, match="F-4E-45MC"):
        tactical.spawn_aircraft(tmp_path, "B-52")
    with pytest.raises(InvalidInputError, match="side"):
        tactical.spawn_aircraft(tmp_path, "F-4E", "neutral")
    with pytest.raises(InvalidInputError, match="distance"):
        tactical.spawn_aircraft(tmp_path, "F-4E", "hostile", 25)

    status = {"session": "s1", "request_seq": "4", "last": "idle"}
    sent: list[tuple[str, str | None]] = []

    def send(_p: Path, line: str, expected_session: str | None = None) -> int:
        sent.append((line, expected_session))
        status.update(request_seq="5", last="spawned Joker-F-4E-45MC-1")
        return 5

    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: dict(status))
    monkeypatch.setattr(dcs_runtime, "send_request", send)
    monkeypatch.setattr(dcs_runtime, "wait_for", lambda f, timeout, interval: f())
    out = tactical.spawn_aircraft(tmp_path, "phantom", "hostile", 3)
    assert sent == [("spawn F-4E-45MC,hostile,5556", "s1")]
    assert out == "Spawned a hostile F-4E-45MC 3 nm ahead as Joker-F-4E-45MC-1."

    def refuse(_p: Path, _line: str, expected_session: str | None = None) -> int:
        status.update(request_seq="6", last="rejected: spawn noplayer")
        return 6

    monkeypatch.setattr(dcs_runtime, "send_request", refuse)
    with pytest.raises(DcsctlError, match="noplayer"):
        tactical.spawn_aircraft(tmp_path, "viper", "friendly")
    monkeypatch.setattr(dcs_runtime, "wait_for", lambda f, timeout, interval: False)
    with pytest.raises(DcsctlError, match="Timed out"):
        tactical.spawn_aircraft(tmp_path, "mig-29")


def test_spawn_request_line_is_accepted_by_the_hook_protocol(tmp_path: Path) -> None:
    # The line spawn_aircraft builds must pass send_request's allow-list; it then fails
    # only because no live hook is running in tmp_path.
    with pytest.raises(InvalidInputError, match="live hook"):
        dcs_runtime.send_request(tmp_path, "spawn F-4E-45MC,hostile,5556")
    with pytest.raises(InvalidInputError, match="Unknown"):
        dcs_runtime.send_request(tmp_path, "spawn F-4E;os.exit,hostile,5556")


def test_spawn_tool_needs_cockpit_commands(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    with pytest.raises(ValueError, match="Enable cockpit commands"):
        agent._ops_tool(
            store, store.settings(), "spawn_aircraft", {"aircraft": "F-4E"}, threading.Event()
        )
