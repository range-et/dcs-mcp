# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Joker cockpit ops (radio, views, Jester, AWACS, Radio TTS, confirm, .miz)."""

from __future__ import annotations

import array
import json
import subprocess
import sys
import threading
import wave
import zipfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl.adapters import (
    cockpit_ops,
    dcs_runtime,
    dcs_tools,
    flight_observation,
    mcp_server,
    native_commands,
    sim_assistant,
    slash_commands,
)
from dcsctl.adapters import tactical as tactical_adapter
from dcsctl.adapters import tts as tts_adapter
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core import crew_ai, lua_data, radio_views, scenario_builder, tactical, tts
from dcsctl.core.aircraft_modules import F14, SUPPORTED
from dcsctl.core.chat import ChatSettings
from dcsctl.core.errors import InvalidInputError


def _write_live_status(dcs_dir: Path, aircraft: str = "F-16C_50", session: str = "s1") -> None:
    root = dcs_dir / "dcsctl"
    root.mkdir(parents=True, exist_ok=True)
    (root / "status.txt").write_text(
        f"seq=1\nphase=simulation\nprotocol=1\nsession={session}\nrequest_seq=0\n"
        f"mission=test\naircraft={aircraft}\nlast=started\nmultiplayer=false\n"
        "paused=false\nmodel_time=10.0\nreal_time=10.0\n",
        encoding="utf-8",
    )


def test_radio_views_and_two_step_confirmation() -> None:
    assert radio_views.parse_radio_sequence("open, f5, 1, 1") == (179, 970, 966, 966)
    assert radio_views.parse_radio_sequence("atc 1 1") == (179, 970, 966, 966)
    assert radio_views.parse_radio_sequence("f10_other 2") == (179, 975, 967)
    assert radio_views.parse_radio_sequence("switch") == (979,)
    with pytest.raises(InvalidInputError, match="Radio menu steps are required"):
        radio_views.parse_radio_sequence("   ")
    with pytest.raises(InvalidInputError, match="At most"):
        radio_views.parse_radio_sequence("open,1,2,3,4,5,6")
    with pytest.raises(InvalidInputError, match="Unknown radio menu step"):
        radio_views.parse_radio_sequence("open,bogus")

    # Desktop-only views (explicitly zero VR commands)
    assert all("vr" not in k for k in radio_views.DESKTOP_VIEW_COMMANDS)
    assert radio_views.resolve_view_command("cockpit") == (7, "F1 Cockpit view")
    assert radio_views.resolve_view_command("active-pause") == (816, "Active Pause toggle")
    assert radio_views.resolve_view_command("kneeboard") == (1587, "Kneeboard ON/OFF")
    with pytest.raises(InvalidInputError, match="Unknown desktop view command"):
        radio_views.resolve_view_command("vr_recenter")

    # 2-step confirmation store: staging, pruning, cap, consume, expiry, cancel
    store: dict[tuple[str, str], radio_views.PendingConfirmation] = {}
    for i in range(65):
        radio_views.stage_confirmation(
            store, f"c{i}", f"id{i}", "F-16C_50", "s1", "Jettison", 1, ttl_s=20.0, now=100.0
        )
    assert len(store) == 64
    # Expired entries pruned on next stage
    staged = radio_views.stage_confirmation(
        store, "live", "id_live", "F-16C_50", "s1", "Jettison", 1, ttl_s=20.0, now=150.0
    )
    assert len(store) == 1
    assert staged.expires_at == 170.0
    assert radio_views.consume_confirmation(store, "live", "s1", now=160.0) == staged
    assert radio_views.consume_confirmation(store, "live", "s1", now=160.0) is None
    radio_views.stage_confirmation(
        store, "exp", "id_exp", "F-16C_50", "s1", "Jettison", None, ttl_s=5.0, now=200.0
    )
    assert radio_views.consume_confirmation(store, "exp", "s1", now=210.0) is None
    # Default monotonic clock path + cancel
    item = radio_views.stage_confirmation(store, "m1", "id_m", "F-16C_50", "s1", "Eject")
    assert item.command_id == "id_m"
    assert radio_views.cancel_confirmation(store, "m1") is True
    assert radio_views.cancel_confirmation(store, "m1") is False
    assert radio_views.consume_confirmation(store, "missing", "s1") is None


def test_f14_jester_crew_ai_and_safety_exclusions() -> None:
    assert "10023" not in {cid for cid, _v, _lbl in crew_ai.JESTER_ACTIONS.values()}
    for variant in sorted(F14):
        assert crew_ai.resolve_jester_action(variant, "break-lock") == (
            "10025",
            1.0,
            "Jester drop radar track",
        )
        assert crew_ai.resolve_jester_action(variant, "iceman hold")[0] == "10088"
    with pytest.raises(InvalidInputError, match="requires an F-14"):
        crew_ai.resolve_jester_action("F-16C_50", "break_lock")
    with pytest.raises(InvalidInputError, match="Unknown Jester/Iceman action"):
        crew_ai.resolve_jester_action("F-14B", "eject_rio")


def test_awacs_brevity_aspect_and_calls() -> None:
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 0.0, 0.0)["aspect"] == "STATIONARY"
    assert tactical.compute_aspect(0.0, 0.0, 0.2, 0.2, 200.0, 0.0)["aspect"] == "HOT"
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, -200.0, 0.0)["aspect"] == "HOT"
    assert (
        tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, -140.0, 140.0)["aspect"] == "FLANKING LEFT"
    )
    assert (
        tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, -140.0, -140.0)["aspect"] == "FLANKING RIGHT"
    )
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 0.0, 200.0)["aspect"] == "BEAMING LEFT"
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 0.0, -200.0)["aspect"] == "BEAMING RIGHT"
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 200.0, 0.0)["aspect"] == "DRAGGING"

    hostile = tactical.TacticalContact(
        name="b1", type_name="MiG-29A", coalition=1, x=18520.0, y=5000.0, z=0.0, vx=-200.0, vz=0.0
    )
    friendly = tactical.TacticalContact(
        name="f1", type_name="F-16C_50", coalition=2, x=9260.0, y=4000.0, z=0.0, vx=200.0, vz=0.0
    )
    base = tactical.TacticalAirbase(name="Vaziani", coalition=2, x=18520.0, y=465.0, z=0.0)

    assert "no friendly airbases" in tactical.format_awacs_call("divert", (), (), 2, 0.0, 0.0, 0.0)
    assert "fuel good" in tactical.format_awacs_call(
        "divert", (), (base,), 2, 0.0, 0.0, 0.0, fuel_kg=500.0
    )
    assert "BINGO" in tactical.format_awacs_call(
        "divert", (), (base,), 2, 0.0, 0.0, 0.0, fuel_kg=10.0
    )
    assert "Vaziani" in tactical.format_awacs_call("vector_home", (), (base,), 2, 0.0, 0.0, 0.0)
    assert "no radar contacts" in tactical.format_awacs_call("declare", (), (), 2, 0.0, 0.0, 0.0)
    assert "FRIENDLY" in tactical.format_awacs_call("declare", (friendly,), (), 2, 0.0, 0.0, 0.0)
    assert "HOSTILE" in tactical.format_awacs_call("declare", (hostile,), (), 2, 0.0, 0.0, 0.0)
    assert "picture clean" in tactical.format_awacs_call(
        "picture", (friendly,), (), 2, 0.0, 0.0, 0.0
    )
    assert "Bullseye" in tactical.format_awacs_call("bullseye", (hostile,), (), 2, 0.0, 0.0, 0.0)
    assert "BRAA 000/10.0" in tactical.format_awacs_call(
        "bogey_dope", (hostile,), (), 2, 0.0, 0.0, 0.0
    )
    assert "Overlord picture: Alpha (MiG-29A)" in tactical.format_awacs_call(
        "picture", (hostile,), (), 2, 0.0, 0.0, 0.0
    )


def test_radio_tts_pcm_filter_and_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    assert tts.apply_radio_filter_pcm(b"", 22050) == b""
    assert tts.apply_radio_filter_pcm(b"\x01", 22050) == b"\x01"
    with pytest.raises(ValueError, match="sample_rate"):
        tts.apply_radio_filter_pcm(b"\x00\x00", 0)
    raw = array.array("h", [0, 16000, -16000, 12000, -12000, 8000]).tobytes()
    out = tts.apply_radio_filter_pcm(raw + b"\xff", 22050)
    assert len(out) == len(raw)
    assert out != raw

    # Backend radio_effect=True (mono WAV filtered, stereo passthrough, missing WAV, non-win32)
    calls: list[str] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> None:
        script = cmd[-1]
        env = kwargs["env"]
        calls.append(script)
        if "SetOutputToWaveFile" in script:
            wav_p = Path(env["DCSCTL_TTS_WAV"])
            ch = (
                1
                if env["DCSCTL_TTS_TEXT"] == "mono"
                else (2 if env["DCSCTL_TTS_TEXT"] == "stereo" else 0)
            )
            if ch:
                with wave.open(str(wav_p), "wb") as wf:
                    wf.setnchannels(ch)
                    wf.setsampwidth(2)
                    wf.setframerate(22050)
                    wf.writeframes(raw * ch)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run", fake_run)
    backend = tts_adapter.WindowsSapiBackend(radio_effect=True)
    backend.speak("mono")
    backend.speak("stereo")
    backend.speak("missing_wav")
    assert any("PlaySync" in c for c in calls)
    # Default non-radio path + blank/non-win32 early returns
    plain = tts_adapter.WindowsSapiBackend(radio_effect=False)
    plain.speak("plain")
    plain.speak("   ")
    monkeypatch.setattr(sys, "platform", "linux")
    plain.speak("ignored")


def test_scenario_builder_lua_parseable_and_miz_packaging(tmp_path: Path) -> None:
    spec = scenario_builder.ScenarioSpec(
        aircraft="F-16C_50",
        airfield="batumi",
        start_mode="airborne",
        time_of_day="sunset",
        bandit_aircraft="MiG-29A",
        bandit_count=2,
        include_awacs=True,
        include_tanker=True,
    )
    lua_src = scenario_builder.build_mission_lua(spec)
    parsed = lua_data.parse(lua_src.replace("mission =", "return", 1)).value
    assert isinstance(parsed, dict)
    assert parsed["theatre"] == "Caucasus"
    assert parsed["start_time"] == 66600
    assert "Texaco-Tanker" in lua_src
    assert "Overlord-AWACS" in lua_src
    assert "Bandit-1-2" in lua_src

    # Cold start without AWACS/bandit/tanker
    cold_spec = scenario_builder.ScenarioSpec(
        aircraft="F-14B", airfield="vaziani", start_mode="cold", include_awacs=False
    )
    cold_lua = scenario_builder.build_mission_lua(cold_spec)
    assert "airdromeId" in cold_lua
    assert "Overlord-AWACS" not in cold_lua

    # Unsupported aircraft / bandit rejected
    with pytest.raises(InvalidInputError, match="Unsupported scenario aircraft"):
        scenario_builder.build_mission_lua(scenario_builder.ScenarioSpec(aircraft="AH-64D_BLK_II"))
    with pytest.raises(InvalidInputError, match="Unsupported bandit aircraft"):
        scenario_builder.build_mission_lua(
            scenario_builder.ScenarioSpec(aircraft="F-16C_50", bandit_aircraft="AH-64D_BLK_II")
        )

    miz_path = scenario_builder.write_scenario_miz(spec, tmp_path, filename="../my_test.miz")
    assert miz_path.parent == tmp_path.resolve()
    assert miz_path.name == "my_test.miz"
    with zipfile.ZipFile(miz_path) as zf:
        assert set(zf.namelist()) >= {
            "mission",
            "theatre",
            "l10n/DEFAULT/dictionary",
            "options",
            "warehouses",
        }
        assert zf.read("theatre").decode("utf-8") == "Caucasus"
    # Default filename & blank sanitized fallback
    assert (
        scenario_builder.write_scenario_miz(cold_spec, tmp_path, filename="!!!").name
        == "joker_scenario.miz"
    )


def test_native_commands_view_and_radio_and_cockpit_ops_adapters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_live_status(tmp_path, aircraft="F-14B", session="s1")
    stop = threading.Event()
    # Disabled / cancelled / empty checks
    with pytest.raises(InvalidInputError, match="disabled or cancelled"):
        native_commands.execute_view(tmp_path, 15, "Map", False, stop, expected_session="s1")
    with pytest.raises(InvalidInputError, match="opt-in"):
        native_commands.execute_radio_menu(tmp_path, (), True, stop, expected_session="s1")
    with pytest.raises(InvalidInputError, match="Session changed"):
        native_commands.execute_view(tmp_path, 15, "Map", True, stop, expected_session="wrong")
    with pytest.raises(InvalidInputError, match="Session changed"):
        native_commands.execute_radio_menu(tmp_path, (179,), True, stop, expected_session="wrong")

    sent: list[str] = []

    def fake_send(_d: Path, wire: str, *, expected_session: str) -> int:
        sent.append(f"{expected_session}:{wire}")
        return len(sent)

    monkeypatch.setattr(native_commands, "send_request", fake_send)
    monkeypatch.setattr(native_commands, "_wait", lambda _d, _s, _q, pfx, _st: pfx)
    assert (
        native_commands.execute_view(tmp_path, 15, "F10 Map", True, stop, expected_session="s1")
        == "F10 Map: sent."
    )
    assert "2 steps" in native_commands.execute_radio_menu(
        tmp_path, (179, 970), True, stop, expected_session="s1"
    )

    monkeypatch.setattr(native_commands, "_wait", lambda *_a: "Cancelled after sending.")
    assert native_commands.execute_view(
        tmp_path, 15, "F10 Map", True, stop, expected_session="s1"
    ).startswith("Cancelled")
    assert native_commands.execute_radio_menu(
        tmp_path, (179,), True, stop, expected_session="s1"
    ).startswith("Cancelled")
    assert dcs_runtime.send_request(tmp_path, "view 15", expected_session="s1") == 1
    assert dcs_runtime.send_request(tmp_path, "radio 179,970,966", expected_session="s1") == 1

    # cockpit_ops high-level adapters
    _check_cockpit_ops_adapters(tmp_path, monkeypatch, stop)


def _check_cockpit_ops_adapters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: threading.Event
) -> None:
    settings_off = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=False)
    settings_on = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(InterruptedError):
        cockpit_ops.send_radio(settings_on, "atc", cancelled)
    with pytest.raises(InterruptedError):
        cockpit_ops.send_view(settings_on, "map", cancelled)
    with pytest.raises(InterruptedError):
        cockpit_ops.send_jester(settings_on, "break_lock", cancelled)
    with pytest.raises(InterruptedError):
        cockpit_ops.confirm_destructive(settings_on, "c1", cancelled)
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.send_radio(settings_off, "atc", stop)
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.send_view(settings_off, "map", stop)
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.send_jester(settings_off, "break_lock", stop)
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.confirm_destructive(settings_off, "c1", stop)

    monkeypatch.setattr(native_commands, "_wait", lambda _d, _s, _q, pfx, _st: pfx)
    assert "sent." in cockpit_ops.send_radio(settings_on, "atc,1", stop)
    assert "sent." in cockpit_ops.send_view(settings_on, "map", stop)
    monkeypatch.setattr(
        native_commands, "execute_jester", lambda *_a, **_kw: "Jester drop radar track: sent."
    )
    assert "sent." in cockpit_ops.send_jester(settings_on, "break_lock", stop)

    # awacs_call
    snap = tactical.TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        contacts=(
            tactical.TacticalContact(
                name="b1",
                type_name="MiG-29A",
                coalition=1,
                x=18520.0,
                y=5000.0,
                z=0.0,
                vx=-200.0,
                vz=0.0,
            ),
        ),
        airbases=(tactical.TacticalAirbase(name="Vaziani", coalition=2, x=0.0, y=465.0, z=0.0),),
    )
    monkeypatch.setattr(tactical_adapter, "fetch_tactical_snapshot", lambda _p: snap)
    monkeypatch.setattr(
        flight_observation,
        "snapshot",
        lambda _p: {
            "fields": {
                "self.Position.x": 0.0,
                "self.Position.z": 0.0,
                "self.Heading": 0.0,
                "self.Name": "F-14B",
            }
        },
    )
    aw = cockpit_ops.awacs_call(tmp_path, "bogey_dope")
    assert aw["mode"] == "bogey_dope"
    assert "HOT" in aw["summary"]
    with pytest.raises(InvalidInputError, match="Unsupported AWACS mode"):
        cockpit_ops.awacs_call(tmp_path, "invalid")

    # build_scenario + invalid airfield
    built = cockpit_ops.build_scenario(
        tmp_path, "f16", airfield="kobuleti", bandit_aircraft="mig-29"
    )
    assert Path(built["path"]).exists()
    assert built["aircraft"] == "F-16C_50"
    with pytest.raises(InvalidInputError):
        cockpit_ops.build_scenario(tmp_path, "f16", airfield="mars")

    # 2-step destructive confirmation end-to-end
    assert "No pending" in cockpit_ops.confirm_destructive(settings_on, "c_none", stop)
    msg = cockpit_ops.stage_destructive("c_ok", "cid1", "F-14B", "s1", "Jettison", 1)
    assert "CONFIRM REQUIRED" in msg
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_kw: "Jettison: executed.")
    assert cockpit_ops.confirm_destructive(settings_on, "c_ok", stop) == "Jettison: executed."


def test_slash_commands_sim_assistant_and_mcp_ops_wiring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_live_status(tmp_path, aircraft="F-14B", session="s1")
    store = ChatStore(tmp_path / "chat")
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    stop = threading.Event()

    # Offline /scenario slash command (all token options + usage)
    assert "Usage:" in (slash_commands.reply(store, "c1", "/scenario", stop) or "")
    sc_out = slash_commands.reply(
        store, "c1", "/scenario f16 airborne dawn batumi extra vs mig-29", stop
    )
    assert sc_out is not None
    assert "Scenario ready:" in sc_out
    assert "F-16C_50" in sc_out

    # Live /radio, /view, /jester, /awacs, /confirm usage + dispatch
    assert "Usage:" in (slash_commands.reply(store, "c1", "/radio", stop) or "")
    assert "Usage:" in (slash_commands.reply(store, "c1", "/view", stop) or "")
    assert "Usage:" in (slash_commands.reply(store, "c1", "/jester", stop) or "")
    monkeypatch.setattr(cockpit_ops, "send_radio", lambda *_a: "Radio ok")
    monkeypatch.setattr(cockpit_ops, "send_view", lambda *_a: "View ok")
    monkeypatch.setattr(cockpit_ops, "send_jester", lambda *_a: "Jester ok")
    monkeypatch.setattr(cockpit_ops, "awacs_call", lambda _p, m: {"summary": f"Overlord {m}"})
    monkeypatch.setattr(cockpit_ops, "confirm_destructive", lambda *_a: "Confirmed ok")
    assert slash_commands.reply(store, "c1", "/radio atc,1", stop) == "Radio ok"
    assert slash_commands.reply(store, "c1", "/view map", stop) == "View ok"
    assert slash_commands.reply(store, "c1", "/jester break_lock", stop) == "Jester ok"
    assert slash_commands.reply(store, "c1", "/awacs", stop) == "Overlord bogey_dope"
    assert slash_commands.reply(store, "c1", "/awacs picture", stop) == "Overlord picture"
    assert slash_commands.reply(store, "c1", "/confirm", stop) == "Confirmed ok"
    assert slash_commands.reply(store, "c1", "/cancel", stop) == "Cancelled."

    # sim_assistant tools and MCP wiring
    _check_assistant_and_mcp_ops_wiring(tmp_path, store, stop)


def _check_assistant_and_mcp_ops_wiring(
    tmp_path: Path, store: ChatStore, stop: threading.Event
) -> None:
    assert len(sim_assistant.schemas()) == 17
    assert sim_assistant.call(tmp_path, "awacs_call", {"mode": "picture"}) == {
        "summary": "Overlord picture"
    }
    with pytest.raises(ValueError, match="mode string"):
        sim_assistant.call(tmp_path, "awacs_call", {"mode": 123})

    settings = store.settings()
    assert sim_assistant._ops_tool(store, settings, "send_radio_menu", {"steps": "atc"}, stop) == (
        "Radio ok",
        {},
    )
    assert sim_assistant._ops_tool(store, settings, "trigger_view", {"name": "map"}, stop) == (
        "View ok",
        {},
    )
    assert sim_assistant._ops_tool(
        store, settings, "command_jester", {"action": "break_lock"}, stop
    ) == ("Jester ok", {})
    assert sim_assistant._ops_tool(store, settings, "confirm_pending_action", {}, stop) == (
        "Confirmed ok",
        {},
    )
    _, sc_res = sim_assistant._ops_tool(
        store, settings, "build_scenario", {"aircraft": "f16"}, stop
    )
    assert sc_res is not None
    assert sc_res["aircraft"] == "F-16C_50"
    for bad_name, bad_args in (
        ("send_radio_menu", {"steps": ""}),
        ("trigger_view", {"name": ""}),
        ("command_jester", {"action": ""}),
        ("build_scenario", {"aircraft": ""}),
    ):
        with pytest.raises(ValueError, match="requires"):
            sim_assistant._ops_tool(store, settings, bad_name, bad_args, stop)

    # Destructive execute_command in _step_tool stages 2-step confirmation instead of raw failure
    discovered = {"cid1": ("F-14B", "s1", "Jettison Stores", "bind")}
    msg, _, _ = sim_assistant._step_tool(
        store,
        settings,
        {
            "function": {
                "name": "execute_command",
                "arguments": json.dumps({"command_id": "cid1", "value": None}),
            }
        },
        "k",
        False,
        discovered,
        stop,
        user_text="jettison stores",
    )
    assert msg is not None
    assert "CONFIRM REQUIRED" in msg
    cockpit_ops.cancel_destructive("assistant")

    # _step_tool dispatch through _ops_tool
    msg_v, _, _ = sim_assistant._step_tool(
        store,
        settings,
        {"function": {"name": "trigger_view", "arguments": '{"name":"map"}'}},
        "k",
        False,
        {},
        stop,
    )
    assert msg_v == "View ok"

    # MCP server ops tools invocation coverage
    server = mcp_server.create_server(store)
    tools_map = {t.name: t.fn for t in server._tool_manager.list_tools()}
    assert tools_map["send_radio_menu"](steps="atc") == "Radio ok"
    assert tools_map["trigger_view"](name="map") == "View ok"
    assert tools_map["command_jester"](action="break_lock") == "Jester ok"
    assert tools_map["awacs_call"](mode="picture") == {"summary": "Overlord picture"}
    assert tools_map["confirm_pending_action"](conversation_id="x") == "Confirmed ok"
    assert tools_map["build_scenario"](aircraft="f16")["aircraft"] == "F-16C_50"

    # Lua hook includes verified allowlisted view and radio handlers
    hook_lua = (Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua").read_text(
        encoding="utf-8"
    )
    assert 'elseif cmd == "view" then' in hook_lua
    assert 'elseif cmd == "radio" then' in hook_lua
    assert "step_radio_queue" in hook_lua


@given(
    own_x=st.floats(-1e5, 1e5, allow_nan=False, allow_infinity=False),
    own_z=st.floats(-1e5, 1e5, allow_nan=False, allow_infinity=False),
    tgt_x=st.floats(-1e5, 1e5, allow_nan=False, allow_infinity=False),
    tgt_z=st.floats(-1e5, 1e5, allow_nan=False, allow_infinity=False),
    vx=st.floats(-500.0, 500.0, allow_nan=False, allow_infinity=False),
    vz=st.floats(-500.0, 500.0, allow_nan=False, allow_infinity=False),
)
def test_compute_aspect_property(
    *, own_x: float, own_z: float, tgt_x: float, tgt_z: float, vx: float, vz: float
) -> None:
    res = tactical.compute_aspect(own_x, own_z, tgt_x, tgt_z, vx, vz)
    assert res["aspect"] in {
        "HOT",
        "FLANKING LEFT",
        "FLANKING RIGHT",
        "BEAMING LEFT",
        "BEAMING RIGHT",
        "DRAGGING",
        "STATIONARY",
    }
    assert int(str(res["speed_kt"])) >= 0
    assert 0 <= int(str(res["track_deg"])) <= 360


@given(
    samples=st.lists(st.integers(-32767, 32767), min_size=0, max_size=64),
    rate=st.sampled_from([8000, 16000, 22050, 44100]),
)
def test_radio_filter_pcm_preserves_even_length_property(samples: list[int], rate: int) -> None:
    raw = array.array("h", samples).tobytes()
    out = tts.apply_radio_filter_pcm(raw, rate)
    assert len(out) == len(raw)


@given(
    aircraft=st.sampled_from(sorted(SUPPORTED)),
    airfield=st.sampled_from(["vaziani", "batumi", "kobuleti"]),
    start_mode=st.sampled_from(["cold", "hot", "runway", "airborne"]),
    time_of_day=st.sampled_from(["dawn", "morning", "noon", "sunset", "night"]),
)
def test_scenario_builder_all_installed_aircraft_valid_lua_property(
    aircraft: str, airfield: str, start_mode: str, time_of_day: str
) -> None:
    spec = scenario_builder.ScenarioSpec.model_validate(
        {
            "aircraft": aircraft,
            "airfield": airfield,
            "start_mode": start_mode,
            "time_of_day": time_of_day,
        }
    )
    lua_src = scenario_builder.build_mission_lua(spec)
    parsed = lua_data.parse(lua_src.replace("mission =", "return", 1)).value
    assert isinstance(parsed, dict)
    assert parsed["theatre"] == "Caucasus"
