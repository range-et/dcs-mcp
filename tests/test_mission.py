# SPDX-License-Identifier: GPL-3.0-or-later
"""Public mission tools and model-selected operations; all final actuators intercepted."""

import io
import json
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from dcsctl.adapters import (
    chat_backend,
    chat_cli,
    credentials,
    dcs_tools,
    flight_observation,
    flight_step,
    mcp_server,
    mission_agent,
    mission_catalog,
    mission_cli,
    mission_tools,
    native_commands,
    slash_commands,
)
from dcsctl.adapters import dcs_runtime as runtime
from dcsctl.adapters.actions import _action_lock
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError, IoError
from dcsctl.core.lua_data import parse
from dcsctl.core.mission import AgentLimits, FlightStep
from dcsctl.core.mission_context import provider_messages
from test_lua_hook import (
    lua,  # noqa: F401 - shared Lua fixture
    native_ready,
)


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_mission_briefing_escaped_physical_newlines(ending: str) -> None:
    result = parse('return {text="first\\' + ending + 'second"}')
    assert result.value["text"] == "first\nsecond"
    with pytest.raises(InvalidInputError):
        parse('return {text="first' + ending + 'second"}')


def test_flight_export_is_observation_only_and_missing_apis_are_absent(lua: Any) -> None:  # noqa: F811
    lua.execute("""
      Export.LoIsOwnshipExportAllowed = function() return true end
      Export.LoGetSelfData = function()
        return {Name='F-15C',Position={x=12,y=40,z=-20},Flags={Human=false}}
      end
      Export.LoGetEngineInfo = function() return {RPM={left=70,right=71},fuel_internal=1000} end
      Export.LoGetNavigationInfo = function() error('unavailable') end
      Export.LoGetTrueAirSpeed = function() return 0/0 end
      callbacks.onSimulationStart()
    """)
    text = lua.globals().files["test/dcsctl\\status.txt"]
    assert "flight.self.Position.x=12" in text
    assert "flight.self.Flags.Human=false" in text
    assert "flight.engine.RPM.left=70" in text
    assert "flight.navigation" not in text
    assert "flight.tas_mps" not in text
    lua.execute(
        "Export.LoIsOwnshipExportAllowed = function() return false end; "
        "callbacks.onSimulationStart()"
    )
    assert "flight." not in lua.globals().files["test/dcsctl\\status.txt"]


@pytest.fixture
def service(tmp_path: Path) -> mission_tools.MissionTools:
    store = ChatStore(tmp_path / "chat")
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt").write_text(
        "protocol=1\nphase=simulation\naircraft=F-15C\nsession=test\npaused=true\n"
        "flight.sample_model_time_s=1\nflight.ias_mps=0\nflight.self.Name=F-15C\n"
        "flight.truncated=false\n",
        encoding="utf-8",
    )
    return mission_tools.MissionTools(store)


def test_fresh_flight_snapshot_and_unknown_fields(service: mission_tools.MissionTools) -> None:
    result = service.call("flight_observe", {})
    assert result["fields"]["ias_mps"] == 0
    assert result["fields"]["truncated"] is False
    assert result["fields"]["self.Name"] == "F-15C"
    assert "engine.RPM.left" not in result["fields"]
    assert result["paused"] is True
    path = service.profile / "dcsctl/status.txt"
    path.write_text("aircraft=F-15C\nsession=test\n")
    with pytest.raises(InvalidInputError, match="unavailable"):
        service.call("flight_observe", {})
    path.write_text("aircraft=F-15C\nsession=test\nflight.ias_mps=nan\n")
    with pytest.raises(InvalidInputError, match="Non-finite"):
        flight_observation.snapshot(service.profile)


def test_waypoint_geometry_reports_bearing_distance_without_steering() -> None:
    fields = {
        "self.Position.x": 0,
        "self.Position.z": 0,
        "self.Heading": 0,
        "route.route.2.world_point.x": 0,
        "route.route.2.world_point.z": 100,
        "route.route.3.world_point.x": 20,
    }
    targets = flight_observation.navigation_targets(fields)
    assert len(targets) == 1
    assert targets[0]["distance_m"] == 100
    assert targets[0]["bearing_deg"] == 90
    assert targets[0]["heading_error_deg"] == 90


def test_oversized_wire_not_published(service: mission_tools.MissionTools) -> None:
    path = service.profile / "dcsctl/status.txt"
    path.write_text("protocol=1\nsession=" + "x" * 100 + "\nrequest_seq=1\nreal_time=1\n")
    with pytest.raises(InvalidInputError, match="256"):
        runtime.send_request(service.profile, "bind " + "x" * 160)
    assert not (service.profile / "dcsctl/request.txt").exists()


def test_observation_uses_launched_player_route_not_selected_approach(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    observation: dict[str, Any] = {
        "aircraft": "F-15C",
        "fields": {
            "self.Position.x": 0,
            "self.Position.z": 0,
            "self.Heading": 0,
            "route.route.1.world_point.x": -999,
            "route.route.1.world_point.z": -999,
        },
    }
    briefing = {
        "players": [
            {"unit": {"type": "P-51D"}, "route": []},
            {
                "unit": {"type": "F-15C", "name": "player"},
                "route": [
                    {"number": 1},
                    {"number": 2, "x": 100, "y": 0, "alt": 1500, "type": "Turning Point"},
                ],
            },
        ]
    }
    service.owner_path.write_text(json.dumps({"briefing": briefing}))
    monkeypatch.setattr(flight_observation, "snapshot", lambda _: observation)
    result = service.observe()
    assert result["mission_targets"][0]["distance_m"] == 100
    assert result["mission_targets"][0]["mission_number"] == 2
    assert result["mission_targets"][0]["unit"] == "player"
    assert "mission_targets" not in observation
    observation["fields"].clear()
    assert service.observe()["mission_targets"] == []


def test_mission_briefing_does_not_execute_scripts_or_expose_enemy_state(tmp_path: Path) -> None:
    path = tmp_path / "mission.miz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "mission",
            """mission = { theatre="Synthetic", descriptionText="intro",
          coalition={blue={country={[1]={plane={group={[1]={units={[1]={skill="Player",type="F-15C"}},
          route={points={[1]={x=1,y=2,alt=100,type="TakeOffParking",
          task={script="not executed"}}}}}}}}}},
          red={secret="never published"}} }""",
        )
        archive.writestr("l10n/DEFAULT/dictionary", 'dictionary = { intro="Test briefing" }')
    result = mission_catalog.briefing(path)
    assert result["briefing"]["descriptionText"] == "Test briefing"
    assert result["players"][0]["route"][0]["type"] == "TakeOffParking"
    assert "never published" not in json.dumps(result)
    assert "not executed" not in json.dumps(result)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mission", 'mission = { value=os.execute("bad") }')
    with pytest.raises(InvalidInputError):
        mission_catalog.briefing(path)


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("unknown", {}),
        ("observe_after", {"seconds": -1}),
        ("mission_pause", {"paused": "true"}),
        ("execute_command", {"command_id": "invented"}),
        ("flight_observe", {"extra": True}),
    ],
)
def test_bad_tool_arguments_never_dispatch(
    service: mission_tools.MissionTools, name: str, args: dict[str, Any]
) -> None:
    with pytest.raises((InvalidInputError, ValidationError)):
        service.call(name, args)


def test_tool_cancellation_and_permissions(service: mission_tools.MissionTools) -> None:
    service.stop.set()
    with pytest.raises(InterruptedError):
        service.call("flight_observe", {})
    assert service.call("mission_stop", {})["status"] == "no_owned_mission"
    with pytest.raises(InvalidInputError):
        service.start("unused.miz")
    service.stop.clear()
    service.store.save_settings(ChatSettings())
    with pytest.raises(InvalidInputError):
        service.pause(False)
    with pytest.raises(InvalidInputError):
        _ = service.profile


def test_shutdown_refuses_unowned_pid(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    service.owner_path.write_text(json.dumps({"pid": 10, "mission": "owned.miz"}))
    monkeypatch.setattr(
        runtime,
        "running_dcs",
        lambda: [runtime.DcsProcess(pid=10, command_line="another.miz")],
    )
    send = MagicMock()
    monkeypatch.setattr(runtime, "send_request", send)
    service.close()
    send.assert_not_called()


def tool_reply(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "call1",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
    }


def test_agent_uses_model_actions_and_always_cleans_up(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(credentials, "load", lambda _: "secret-test-key")
    responses = iter(
        [
            tool_reply("flight_observe", {}),
            tool_reply("finish", {"outcome": "blocked", "summary": "No route"}),
        ]
    )
    monkeypatch.setattr(mission_agent, "complete", lambda *_: next(responses))
    closed = MagicMock(return_value={"status": "closed"})
    monkeypatch.setattr(mission_tools.MissionTools, "close", closed)
    log = tmp_path / "run.jsonl"
    result = mission_agent.run(
        service.store, "Goal, not code", "test-model", log, AgentLimits(max_steps=5)
    )
    assert result["outcome"] == "blocked"
    assert result["verification"] == "agent_claim_only"
    closed.assert_called_once()
    events = [json.loads(line) for line in log.read_text().splitlines()]
    assert [e["data"]["name"] for e in events if e["event"] == "tool_request"] == [
        "flight_observe",
        "finish",
    ]
    assert "secret-test-key" not in log.read_text()


def test_agent_bad_provider_output_has_no_action_and_closes(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(credentials, "load", lambda _: "test-key")
    monkeypatch.setattr(mission_agent, "complete", lambda *_: {"tool_calls": []})
    closed = MagicMock(return_value={"status": "closed"})
    monkeypatch.setattr(mission_tools.MissionTools, "close", closed)
    result = mission_agent.run(
        service.store, "test", "test", tmp_path / "bad.jsonl", AgentLimits(max_steps=2)
    )
    assert result["outcome"] == "failed"
    closed.assert_called_once()


@pytest.mark.parametrize("mutating", [False, True])
def test_model_batches_only_readonly_calls(
    service: mission_tools.MissionTools,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutating: bool,
) -> None:
    monkeypatch.setattr(credentials, "load", lambda _: "key")
    first = tool_reply("flight_observe", {})
    second = tool_reply(
        "mission_pause" if mutating else "flight_observe", {"paused": False} if mutating else {}
    )
    second["tool_calls"][0]["id"] = "call2"
    first["tool_calls"].extend(second["tool_calls"])
    monkeypatch.setattr(mission_agent, "complete", lambda *_: first)
    call = MagicMock(return_value={"observed": True})
    monkeypatch.setattr(mission_tools.MissionTools, "call", call)
    log = tmp_path / "batch.jsonl"
    mission_agent.run(service.store, "goal", "test", log, AgentLimits(max_steps=1))
    assert call.call_count == (0 if mutating else 2)
    assert ("Batch not sent" in log.read_text()) is mutating


@pytest.mark.parametrize(
    "raw",
    [
        b"x" * 524289,
        b"[]",
        b"{}",
        b'{"choices":[]}',
        b'{"choices":[null]}',
        b'{"choices":[{"message":null}]}',
    ],
)
def test_provider_rejects_invalid_responses(raw: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_: MagicMock(open=lambda *_a, **_k: io.BytesIO(raw)),
    )
    with pytest.raises(ValueError, match="Provider"):
        mission_agent.complete("model", "key", [])


def test_provider_contract_and_private_reasoning_not_retained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def opened(request: Any, **kwargs: Any) -> Any:
        assert request.full_url == "https://openrouter.ai/api/v1/chat/completions"
        payload = json.loads(request.data)
        assert payload["tool_choice"] == "required"
        assert payload["parallel_tool_calls"] is False
        assert payload["reasoning"] == {"effort": "medium", "exclude": True}
        assert payload["tools"]
        assert kwargs["timeout"] == 60
        message = {**tool_reply("flight_observe", {}), "reasoning": "private"}
        return io.BytesIO(json.dumps({"choices": [{"message": message}]}).encode())

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_: MagicMock(open=opened))
    result = mission_agent.complete("model", "key", [], AgentLimits(reasoning_effort="medium"))
    assert "reasoning" not in result


def test_start_pause_stop_lifecycle(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = service.profile / "Scripts/Hooks/dcsctl-hook.lua"
    hook.parent.mkdir(parents=True)
    hook.write_text("test")
    running: list[runtime.DcsProcess] = []
    monkeypatch.setattr(runtime, "running_dcs", lambda: running)
    monkeypatch.setattr(mission_catalog, "briefing", lambda _: {"sha256": "abc"})
    monkeypatch.setattr(runtime, "find_install", lambda: None)
    monkeypatch.setattr(time, "time", lambda: 0)

    def launch(_install: Any, path: Path) -> int:
        running.append(runtime.DcsProcess(pid=123, command_line=str(path)))
        return 123

    monkeypatch.setattr(runtime, "launch", launch)
    monkeypatch.setattr(service.stop, "wait", lambda _: False)
    assert service.call("mission_start", {"mission": "test.miz"})["status"] == "cockpit_loaded"
    assert json.loads(service.owner_path.read_text())["pid"] == 123
    with pytest.raises(InvalidInputError, match="already running"):
        service.start("test.miz")
    monkeypatch.setattr(runtime, "send_request", lambda *_a, **_k: 1)
    monkeypatch.setattr(native_commands, "_wait", lambda *_: "unpause accepted")
    assert service.call("mission_pause", {"paused": False})["paused"] is False
    monkeypatch.setattr(runtime, "send_request", lambda *_: running.clear())
    assert service.call("mission_stop", {})["status"] == "closed"
    assert not running
    assert not service.owner_path.exists()


def test_start_failure_and_cancel_cleanup(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mission_catalog, "briefing", lambda _: {"sha256": "abc"})
    monkeypatch.setattr(runtime, "running_dcs", lambda: [])
    with pytest.raises(InvalidInputError, match="Install"):
        service.start("test.miz")
    hook = service.profile / "Scripts/Hooks/dcsctl-hook.lua"
    hook.parent.mkdir(parents=True)
    hook.write_text("test")
    monkeypatch.setattr(runtime, "find_install", lambda: None)
    monkeypatch.setattr(runtime, "launch", lambda *_: 1)
    closed = MagicMock()
    monkeypatch.setattr(service, "close", closed)
    monkeypatch.setattr(service.stop, "wait", lambda _: True)
    with pytest.raises(InterruptedError):
        service.start("test.miz")
    closed.assert_called_once()


@pytest.mark.parametrize("closes", [True, False])
def test_shutdown_fallback_and_failure(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch, closes: bool
) -> None:
    service.owner_path.write_text(json.dumps({"pid": 10, "mission": "owned.miz"}))
    monkeypatch.setattr(
        runtime, "running_dcs", lambda: [runtime.DcsProcess(pid=10, command_line="owned.miz")]
    )
    monkeypatch.setattr(runtime, "send_request", MagicMock(side_effect=OSError("unavailable")))
    close = MagicMock()
    monkeypatch.setattr(runtime, "request_window_close", close)
    answers = iter([False, closes])
    monkeypatch.setattr(runtime, "wait_for", lambda *_: next(answers))
    if closes:
        assert service.close()["status"] == "closed"
    else:
        with pytest.raises(InvalidInputError, match="did not close"):
            service.close()
    assert close.call_count == 2


def test_search_execute_and_observe_share_dispatch(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dcs_tools, "list_commands", lambda *_: {"commands": []})
    assert service.call("search_commands", {"query": "gear"}) == {"commands": []}
    execute = MagicMock(return_value="sent")
    monkeypatch.setattr(dcs_tools, "execute", execute)
    assert (
        service.call(
            "execute_command", {"command_id": "a" * 20, "aircraft": "F-15C", "session": "test"}
        )
        == "sent"
    )
    assert execute.call_args.args[4] == "test"
    assert service.call("observe_after", {"seconds": 0.001})["aircraft"] == "F-15C"
    monkeypatch.setattr(service.stop, "wait", lambda _: True)
    with pytest.raises(InterruptedError):
        service.call("observe_after", {"seconds": 1.0})


def test_cli_has_same_tools_and_runner(
    service: mission_tools.MissionTools,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = str(service.store.path.parent)
    assert mission_cli.main(["--home", home, "tools"]) == 0
    assert "flight_observe" in capsys.readouterr().out
    assert mission_cli.main(["--home", home, "call", "flight_observe"]) == 0
    assert "F-15C" in capsys.readouterr().out
    args = tmp_path / "args.json"
    args.write_text('{"outcome":"blocked","summary":"test"}')
    assert mission_cli.main(["--home", home, "call", "finish", "--file", str(args)]) == 1
    instructions = tmp_path / "instructions.txt"
    instructions.write_text("Goal supplied as text")
    run = MagicMock(return_value={"outcome": "blocked"})
    monkeypatch.setattr(mission_agent, "run", run)
    assert (
        mission_cli.main(
            [
                "--home",
                home,
                "run",
                "--instructions",
                str(instructions),
                "--model",
                "test",
                "--output",
                str(tmp_path / "log"),
            ]
        )
        == 1
    )
    assert run.call_args.args[1] == "Goal supplied as text"


def test_recorder_redaction_and_observation_thread(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = mission_agent.Recorder(tmp_path / "record.jsonl", "secret")
    recorder.append("error", "no secret here")
    assert "secret" not in recorder.path.read_text()
    done = threading.Event()
    ticks = iter([False, False, False, True])
    monkeypatch.setattr(done, "wait", lambda _: next(ticks))
    mission_agent._record_flight(service, recorder, done)
    assert recorder.path.read_text().count('"event": "telemetry"') == 1


def test_agent_preconditions(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "run.jsonl"
    monkeypatch.setattr(credentials, "load", lambda _: "")
    with pytest.raises(InvalidInputError, match="Configure OpenRouter"):
        mission_agent.run(service.store, "goal", "model", log, AgentLimits())
    monkeypatch.setattr(credentials, "load", lambda _: "key")
    log.write_text("preserved")
    with pytest.raises(InvalidInputError, match="never overwritten"):
        mission_agent.run(service.store, "goal", "model", log, AgentLimits())
    assert log.read_text() == "preserved"


@pytest.mark.parametrize(
    "case",
    [
        "cancel_before",
        "cancel_after",
        "settings",
        "bad_item",
        "bad_function",
        "bad_args",
        "tool_error",
        "cleanup_error",
        "steps",
    ],
)
def test_agent_failure_boundaries(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    monkeypatch.setattr(credentials, "load", lambda _: "key")
    stop = threading.Event()
    if case == "cancel_before":
        stop.set()

    def complete(*_: Any) -> dict[str, Any]:
        if case == "cancel_after":
            stop.set()
        if case == "settings":
            service.store.save_settings(ChatSettings())
        if case == "bad_item":
            return {"tool_calls": [None]}
        if case == "bad_function":
            return {"tool_calls": [{"type": "function", "id": "1", "function": None}]}
        response = tool_reply("unknown" if case == "tool_error" else "flight_observe", {})
        if case == "bad_args":
            response["tool_calls"][0]["function"]["arguments"] = "[]"
        return response

    monkeypatch.setattr(mission_agent, "complete", complete)
    if case == "cleanup_error":
        monkeypatch.setattr(
            mission_tools.MissionTools, "close", MagicMock(side_effect=OSError("close failed"))
        )
    log = tmp_path / "run.jsonl"
    result = mission_agent.run(service.store, "goal", "model", log, AgentLimits(max_steps=2), stop)
    if case in {"bad_item", "bad_function", "bad_args", "settings", "cleanup_error"}:
        assert result["outcome"] == "failed"
    else:
        assert result["outcome"] == "limit_reached"
    if case == "cleanup_error":
        assert result["cleanup_error"] == "close failed"
    if case == "tool_error":
        assert "Unknown mission tool" in log.read_text()


def test_sampler_cancellation_file_and_missing_observations(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = mission_agent.Recorder(tmp_path / "run.jsonl")
    recorder.append("start", {"secret_configured": False})
    recorder.path.with_suffix(".cancel").touch()
    done = threading.Event()
    ticks = iter([False, True])
    monkeypatch.setattr(done, "wait", lambda _: next(ticks))
    monkeypatch.setattr(flight_observation, "snapshot", MagicMock(side_effect=OSError("offline")))
    mission_agent._record_flight(service, recorder, done)
    assert service.stop.is_set()


def test_start_timeout_cleans_up(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = service.profile / "Scripts/Hooks/dcsctl-hook.lua"
    hook.parent.mkdir(parents=True)
    hook.touch()
    monkeypatch.setattr(mission_catalog, "briefing", lambda _: {"sha256": "abc"})
    monkeypatch.setattr(runtime, "running_dcs", lambda: [])
    monkeypatch.setattr(runtime, "find_install", lambda: None)
    monkeypatch.setattr(runtime, "launch", lambda *_: 1)
    monkeypatch.setattr(runtime, "bridge_status", lambda _: {"phase": "loading"})
    monkeypatch.setattr(service.stop, "wait", lambda _: False)
    ticks = iter([0, 1, 601])
    monkeypatch.setattr(time, "monotonic", lambda: next(ticks))
    close = MagicMock()
    monkeypatch.setattr(service, "close", close)
    with pytest.raises(InvalidInputError, match="timed out"):
        service.start("test.miz")
    close.assert_called_once()


def test_mission_catalog_rejects_invalid_and_large_files(tmp_path: Path) -> None:
    path = tmp_path / "mission.miz"
    with pytest.raises(InvalidInputError, match="existing"):
        mission_catalog.briefing(path)
    with path.open("wb") as stream:
        stream.truncate(256_000_001)
    with pytest.raises(InvalidInputError, match="archive exceeds"):
        mission_catalog.briefing(path)
    for content, error in [("x" * 2_000_001, "table exceeds"), ("wrong = {}", "assignment")]:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("mission", content)
        with pytest.raises(InvalidInputError, match=error):
            mission_catalog.briefing(path)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "mission", "mission = {coalition={units=1,other={units={1,{skill='AI'}}}}}"
        )
    assert mission_catalog.briefing(path)["players"] == []


def test_chat_and_terminal_mission_paths(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    call = MagicMock(return_value={"status": "observed"})
    monkeypatch.setattr(mission_tools.MissionTools, "call", call)
    stop = threading.Event()
    for text in (
        "/flight",
        "/mission start a.miz",
        "/mission stop",
        "/mission pause",
        "/mission resume",
        "/mission briefing a.miz",
        '/mission step {"aircraft":"F-15C","session":"test","seconds":1,"axes":[]}',
    ):
        assert "observed" in str(slash_commands.reply(service.store, "chat", text, stop))
    assert "start|briefing" in str(
        slash_commands.reply(service.store, "chat", "/mission help", stop)
    )
    stop.set()
    with pytest.raises(InterruptedError):
        chat_backend._respond(service.store, "chat", "hello", stop)
    main = MagicMock(return_value=7)
    monkeypatch.setattr(mission_cli, "main", main)
    assert chat_cli.main(["mission", "tools"]) == 7
    main.assert_called_once_with(["tools"])


@pytest.mark.anyio
async def test_mcp_mission_wrappers(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("start", "close", "pause", "call"):
        monkeypatch.setattr(mission_tools.MissionTools, name, lambda *_: {"status": "mocked"})
    server = mcp_server.create_server(service.store)
    cases: list[tuple[str, dict[str, Any]]] = [
        ("mission_start", {"mission": "a.miz"}),
        ("mission_stop", {}),
        ("mission_pause", {"paused": True}),
        ("flight_observe", {}),
        ("mission_briefing", {"mission": "a.miz"}),
        ("observe_after", {"seconds": 1}),
        ("flight_step", {"aircraft": "F-15C", "session": "test", "seconds": 1, "axes": []}),
    ]
    for name, args in cases:
        assert await server.call_tool(name, args)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_provider_history_compacts_observations_without_mutating_evidence() -> None:
    observation = {
        "fields": {
            "self.Position.x": 1,
            "self.Position.z": 2,
            "sample_model_time_s": 3,
            "ias_mps": 100,
            "self.PositionAsMatrix.p.x": 999,
            "engine.RPM.left": 67,
        },
        "session": "test",
        "paused": True,
    }
    messages = [
        {"role": "user", "content": "goal"},
        {"role": "tool", "content": json.dumps(observation)},
    ]
    messages += [{"role": "assistant", "content": "action"} for _ in range(16)]
    messages += [
        {"role": "tool", "content": json.dumps({"observation": observation})},
        {
            "role": "tool",
            "content": json.dumps(
                {"simulator": {"session": "test", "flight.engine.RPM.left": "0", "irrelevant": "x"}}
            ),
        },
        {"role": "tool", "content": '"acknowledged"'},
        {"role": "tool", "content": '{"error":"not sent"}'},
    ]
    before = json.dumps(messages)
    compact = provider_messages(messages)
    assert json.dumps(messages) == before
    assert json.loads(compact[1]["content"])["historical_sample"]["ias_mps"] == 100
    assert "PositionAsMatrix" not in json.dumps(compact)
    assert json.loads(compact[-4]["content"])["observation"]["paused"] is True
    assert "irrelevant" not in compact[-3]["content"]
    assert json.loads(compact[-1]["content"])["error"] == "not sent"


def test_lua_step_applies_vector_then_pauses_without_a_pilot(lua: Any) -> None:  # noqa: F811
    native_ready(lua)
    lua.execute("model_time=0; Sim.getModelTime=function() return model_time end")
    lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.execute("paused=true")
    status = lua.globals().request(
        "1 1234-10000-0 2 11 step 2_axis_a2001cdnil:0.1,axis_a2002cdnil:0\n"
    )
    assert "step accepted" in status
    assert not lua.globals().paused
    assert list(lua.globals().commands.values()) == [2001, 2002]
    lua.execute("model_time=2; now=now+1; callbacks.onSimulationFrame()")
    assert lua.globals().paused
    assert "step completed" in lua.globals().files["test/dcsctl\\status.txt"]
    assert len(lua.globals().commands) == 2


@pytest.mark.parametrize(
    "arg",
    ["11_", "0_", "1_foo", "1_,", "1_axis_a2001cdnil:2", "1_axis_a2001cdnil:0,axis_a2001cdnil:1"],
)
def test_invalid_step_never_resumes_or_sends(lua: Any, arg: str) -> None:  # noqa: F811
    native_ready(lua)
    lua.globals().request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.execute("paused=true")
    lua.globals().request(f"1 1234-10000-0 2 11 step {arg}\n")
    assert lua.globals().paused
    assert len(lua.globals().commands) == 0


@pytest.mark.parametrize(
    "case",
    [
        "success",
        "disabled",
        "duplicate",
        "missing",
        "wrong_session",
        "multiplayer",
        "cancel",
        "changed",
        "rejected",
        "timeout",
    ],
)
def test_step_execution_boundaries(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    axis = Tool(
        "axis",
        "axis_a2001cdnil",
        "axis",
        "Pitch",
        "Flight",
        value_schema='{"type":"number","minimum":-1,"maximum":1}',
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda *_: (axis,))
    state = {"aircraft": "F-15C", "session": "test", "multiplayer": "false", "paused": "true"}
    calls = 0

    def identity(_: Any) -> dict[str, str]:
        nonlocal calls
        calls += 1
        if calls > 1:
            state.update(
                request_seq="0" if calls == 2 else "1", last="step accepted", paused="false"
            )
            if calls > 3:
                state.update(last="step completed", paused="true")
            if case == "changed":
                state["session"] = "other"
            if case == "rejected":
                state["last"] = "request failed"
        return state

    monkeypatch.setattr(dcs_tools, "identity", identity)
    monkeypatch.setattr(
        flight_observation, "snapshot", lambda _: {"paused": state["paused"] == "true"}
    )
    send = MagicMock(return_value=1)
    monkeypatch.setattr(runtime, "send_request", send)
    monkeypatch.setattr(service.stop, "wait", lambda _: case == "cancel")
    axes = [{"command_id": dcs_tools.command_id(axis), "value": 0.1}]
    if case == "duplicate":
        axes *= 2
    if case == "missing":
        axes[0]["command_id"] = "0" * 20
    if case == "wrong_session":
        state["session"] = "other"
    if case == "multiplayer":
        state["multiplayer"] = "true"
    if case == "disabled":
        service.store.save_settings(ChatSettings())
    if case == "timeout":
        ticks = iter([0, 100])
        monkeypatch.setattr(time, "monotonic", lambda: next(ticks))
    args = {"aircraft": "F-15C", "session": "test", "axes": axes, "seconds": 2}
    if case == "success":
        result = service.call("flight_step", args)
        assert result == {"mode": "stepped_simulation", "observation": {"paused": True}}
        assert send.call_count == 1
    else:
        with pytest.raises((InvalidInputError, InterruptedError)):
            flight_step.execute(
                service.store.settings(), FlightStep.model_validate(args), service.stop
            )
        if case in {"disabled", "duplicate", "missing", "wrong_session", "multiplayer"}:
            send.assert_not_called()
        if case in {"cancel", "timeout"}:
            assert send.call_args.args[1] == "pause"


@pytest.mark.parametrize("partial", [False, True])
def test_owner_write_failure_closes_launched_process(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch, partial: bool
) -> None:
    hook = service.profile / "Scripts/Hooks/dcsctl-hook.lua"
    hook.parent.mkdir(parents=True)
    hook.touch()
    monkeypatch.setattr(mission_catalog, "briefing", lambda _: {"sha256": "abc"})
    running: list[runtime.DcsProcess] = []
    monkeypatch.setattr(runtime, "running_dcs", lambda: running)
    monkeypatch.setattr(runtime, "find_install", lambda: None)

    def launch(_install: Any, path: Path) -> int:
        running.append(runtime.DcsProcess(pid=123, command_line=str(path)))
        return 123

    monkeypatch.setattr(runtime, "launch", launch)

    def broken(path: Path, data: bytes) -> None:
        with pytest.raises(IoError), _action_lock(service.store.path.parent):
            pass
        if partial:
            path.with_suffix(".tmp").write_bytes(data[:1])
        raise OSError("owner write failed")

    monkeypatch.setattr(mission_tools, "_atomic", broken)
    quit_request = MagicMock(side_effect=lambda *_a, **_k: running.clear())
    monkeypatch.setattr(runtime, "send_request", quit_request)
    with pytest.raises(OSError, match="owner write failed"):
        service.start("test.miz")
    assert not running
    quit_request.assert_called_once()
    assert not service.owner_path.exists()


def test_completed_agent_with_cleanup_failure_is_failed(
    service: mission_tools.MissionTools, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(credentials, "load", lambda _: "key")
    monkeypatch.setattr(
        mission_agent,
        "complete",
        lambda *_: tool_reply("finish", {"outcome": "completed", "summary": "done"}),
    )
    monkeypatch.setattr(
        mission_tools.MissionTools, "close", MagicMock(side_effect=OSError("close failed"))
    )
    result = mission_agent.run(
        service.store, "test", "model", tmp_path / "cleanup.jsonl", AgentLimits(max_steps=1)
    )
    assert result["outcome"] == "failed"
    assert result["agent_outcome"] == "completed"
    assert result["cleanup_error"] == "close failed"
    instructions = tmp_path / "goal.txt"
    instructions.write_text("test")
    monkeypatch.setattr(mission_agent, "run", lambda *_a: result)
    assert (
        mission_cli.main(
            [
                "--home",
                str(service.store.path.parent),
                "run",
                "--instructions",
                str(instructions),
                "--model",
                "mock",
                "--output",
                str(tmp_path / "unused.jsonl"),
            ]
        )
        == 1
    )
    assert json.loads((tmp_path / "cleanup.jsonl").read_text().splitlines()[-1])["data"] == result


def test_explicit_pause_cancels_step_and_allows_next_step(lua: Any) -> None:  # noqa: F811
    native_ready(lua)
    lua.execute("model_time=0; Sim.getModelTime=function() return model_time end")
    request = lua.globals().request
    request("1 1234-10000-0 1 10 catalog F-15C\n")
    lua.execute("paused=true")
    assert "step accepted" in request("1 1234-10000-0 2 11 step 2_axis_a2001cdnil:0.1\n")
    assert "pause accepted" in request("1 1234-10000-0 3 12 pause\n")
    assert lua.globals().paused
    assert "step accepted" in request("1 1234-10000-0 4 13 step 2_axis_a2001cdnil:0.2\n")
    lua.execute("model_time=2; now=now+1; callbacks.onSimulationFrame()")
    assert lua.globals().paused


@pytest.mark.parametrize("replace_during_close", [False, True])
def test_stale_client_preserves_new_mission_owner(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch, replace_during_close: bool
) -> None:
    old = {"pid": 101, "mission": "A.miz", "started": 1}
    newer = {"pid": 202, "mission": "B.miz", "started": 2}
    service._owner = old
    service.owner_path.write_text(json.dumps(old if replace_during_close else newer))
    running = [
        runtime.DcsProcess(
            pid=101 if replace_during_close else 202,
            command_line="A.miz" if replace_during_close else "B.miz",
        )
    ]
    monkeypatch.setattr(runtime, "running_dcs", lambda: running)

    monkeypatch.setattr(runtime, "wait_for", lambda predicate, *_: predicate())
    monkeypatch.setattr(runtime, "request_window_close", MagicMock())

    def quit_old(*_args: Any) -> None:
        running[:] = [runtime.DcsProcess(pid=202, command_line="B.miz")]
        service.owner_path.write_text(json.dumps(newer))

    sent = MagicMock(side_effect=quit_old)
    monkeypatch.setattr(runtime, "send_request", sent)
    assert service.close()["status"] == "ownership_changed"
    assert json.loads(service.owner_path.read_text()) == newer
    assert sent.call_count == int(replace_during_close)
    fresh = mission_tools.MissionTools(service.store)
    monkeypatch.setattr(runtime, "send_request", lambda *_: running.clear())
    assert fresh.close() == {"status": "closed", "pid": 202}
    assert not running


def test_stale_client_preserves_unrecognized_record(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    service._owner = {"pid": 1, "mission": "old.miz"}
    service.owner_path.write_text("unrecognized record")
    monkeypatch.setattr(runtime, "running_dcs", lambda: [])
    assert service.close()["status"] == "ownership_changed"
    assert service.owner_path.read_text() == "unrecognized record"


@pytest.mark.parametrize("same_owner", [False, True])
def test_owner_comparison_includes_launch_and_holds_lock(
    service: mission_tools.MissionTools, monkeypatch: pytest.MonkeyPatch, same_owner: bool
) -> None:
    owner = {"pid": 101, "mission": "same.miz", "started": 1}
    service._owner = owner
    record = owner if same_owner else {**owner, "started": 2}
    service.owner_path.write_text(json.dumps(record))
    monkeypatch.setattr(runtime, "running_dcs", lambda: [])
    read = Path.read_bytes
    unlink = Path.unlink

    def locked_read(path: Path) -> bytes:
        with pytest.raises(IoError), _action_lock(service.store.path.parent):
            pass
        return read(path)

    def locked_unlink(path: Path, **kwargs: Any) -> None:
        with pytest.raises(IoError), _action_lock(service.store.path.parent):
            pass
        unlink(path, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", locked_read)
    monkeypatch.setattr(Path, "unlink", locked_unlink)
    assert service.close()["status"] == ("closed" if same_owner else "ownership_changed")
    assert service.owner_path.exists() is not same_owner
    assert service._owner is None
