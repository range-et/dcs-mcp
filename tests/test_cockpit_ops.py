# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Joker cockpit ops (radio, views, Jester, AWACS, Radio TTS, confirm, .miz)."""

from __future__ import annotations

import array
import json
import math
import re
import subprocess
import sys
import tempfile
import threading
import wave
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from dcsctl.adapters import (
    catalog_tools,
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
        tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, -140.0, 140.0)["aspect"] == "FLANKING RIGHT"
    )
    assert (
        tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, -140.0, -140.0)["aspect"] == "FLANKING LEFT"
    )
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 0.0, 200.0)["aspect"] == "BEAMING RIGHT"
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 0.0, -200.0)["aspect"] == "BEAMING LEFT"
    assert tactical.compute_aspect(0.0, 0.0, 1000.0, 0.0, 200.0, 0.0)["aspect"] == "DRAGGING"

    hostile = tactical.TacticalContact(
        name="b1", type_name="MiG-29A", coalition=1, x=18520.0, y=5000.0, z=0.0, vx=-200.0, vz=0.0
    )
    friendly = tactical.TacticalContact(
        name="f1", type_name="F-16C_50", coalition=2, x=9260.0, y=4000.0, z=0.0, vx=200.0, vz=0.0
    )
    neutral = tactical.TacticalContact(
        name="n1", type_name="Yak-40", coalition=0, x=5000.0, y=3000.0, z=0.0, vx=100.0, vz=0.0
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
    assert "NEUTRAL" in tactical.format_awacs_call("declare", (neutral,), (), 2, 0.0, 0.0, 0.0)
    assert "picture clean" in tactical.format_awacs_call(
        "picture", (friendly, neutral), (), 2, 0.0, 0.0, 0.0
    )
    assert "clean" in tactical.format_gci_picture((neutral,), 2, 0.0, 0.0, 0.0).lower()
    assert "unavailable" in tactical.format_awacs_call("bullseye", (hostile,), (), 2, 0.0, 0.0, 0.0)
    assert "Bullseye 090/10.0" in tactical.format_awacs_call(
        "bullseye", (hostile,), (), 2, 0.0, 0.0, 0.0, bullseye_x=18520.0, bullseye_z=-18520.0
    )
    assert "BRAA 000/10.0" in tactical.format_awacs_call(
        "bogey_dope", (hostile,), (), 2, 0.0, 0.0, 0.0
    )
    assert "Overlord picture: Alpha (MiG-29A)" in tactical.format_awacs_call(
        "picture", (hostile,), (), 2, 0.0, 0.0, 0.0
    )
    parsed_tsv = tactical.parse_tactical_tsv("1\ts1\t10.0\nPLAYER\t2\nBULLSEYE\t-100.0\t250.5\n")
    assert parsed_tsv.bullseye_x == -100.0
    assert parsed_tsv.bullseye_z == 250.5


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

    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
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
        return SimpleNamespace(returncode=0, poll=lambda: 0, terminate=lambda: None)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", fake_run)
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

    # Unsupported or uninstalled aircraft / bandit rejected
    with pytest.raises(InvalidInputError, match="Unsupported scenario aircraft"):
        scenario_builder.build_mission_lua(scenario_builder.ScenarioSpec(aircraft="AH-64D_BLK_II"))
    with pytest.raises(InvalidInputError, match="not installed"):
        scenario_builder.build_mission_lua(
            scenario_builder.ScenarioSpec(aircraft="F-16C_50"),
            installed_aircraft=frozenset({"F-15C"}),
        )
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
    # Explicit filename refuses silent overwrite unless overwrite=True
    with pytest.raises(InvalidInputError, match="already exists"):
        scenario_builder.write_scenario_miz(spec, tmp_path, filename="my_test.miz")
    assert (
        scenario_builder.write_scenario_miz(spec, tmp_path, filename="my_test.miz", overwrite=True)
        == miz_path
    )
    # Default filenames encode options and auto-increment instead of overwriting
    d1 = scenario_builder.write_scenario_miz(spec, tmp_path)
    d2 = scenario_builder.write_scenario_miz(spec, tmp_path)
    assert "vs_MiG-29A_x2" in d1.name
    assert "tanker" in d1.name
    assert d2.name == f"{d1.stem}_2.miz"
    d_noawacs = scenario_builder.write_scenario_miz(cold_spec, tmp_path)
    assert "noawacs" in d_noawacs.name
    # Blank sanitized fallback
    assert (
        scenario_builder.write_scenario_miz(cold_spec, tmp_path, filename="!!!").name
        == "joker_scenario.miz"
    )
    # Atomic cleanup on zip write error leaves no partial archive or temp file
    orig_writestr = zipfile.ZipFile.writestr

    def _boom(*_a: Any, **_kw: Any) -> None:
        raise OSError("disk full")

    try:
        zipfile.ZipFile.writestr = _boom  # type: ignore[method-assign]
        with pytest.raises(OSError, match="disk full"):
            scenario_builder.write_scenario_miz(cold_spec, tmp_path, filename="atomic_fail.miz")
    finally:
        zipfile.ZipFile.writestr = orig_writestr  # type: ignore[method-assign]
    assert not (tmp_path / "atomic_fail.miz").exists()
    assert not list(tmp_path.glob(".tmp_*.miz"))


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
    monkeypatch.setattr(
        native_commands,
        "jester_catalogue",
        lambda *_a, **_kw: [native_commands.Binding("10025", "BREAK LOCK", "Jester/Iceman")],
    )
    assert native_commands.execute_jester(
        tmp_path, "F-14B", "10025", 1.0, True, stop, expected_session="s1"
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
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.send_radio(settings_off, "atc", stop)
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.send_view(settings_off, "map", stop)
    with pytest.raises(InvalidInputError, match="Enable cockpit"):
        cockpit_ops.send_jester(settings_off, "break_lock", stop)

    monkeypatch.setattr(native_commands, "_wait", lambda _d, _s, _q, pfx, _st: pfx)
    assert "sent." in cockpit_ops.send_radio(settings_on, "atc,1", stop)
    assert "sent." in cockpit_ops.send_view(settings_on, "map", stop)
    monkeypatch.setattr(
        native_commands, "execute_jester", lambda *_a, **_kw: "Jester drop radar track: sent."
    )
    assert "sent." in cockpit_ops.send_jester(settings_on, "break_lock", stop)

    # awacs_call + build_scenario + 2-step confirmation
    _check_awacs_scenario_and_confirm_adapters(tmp_path, monkeypatch, settings_on, stop)


def _check_awacs_scenario_and_confirm_adapters(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    settings_on: ChatSettings,
    stop: threading.Event,
) -> None:
    # awacs_call (valid + bullseye + session mismatch + missing position)
    snap = tactical.TacticalSnapshot(
        session="s1",
        model_time_s=10.0,
        own_coalition=2,
        bullseye_x=18520.0,
        bullseye_z=-18520.0,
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
            "session": "s1",
            "fields": {
                "self.Position.x": 0.0,
                "self.Position.z": 0.0,
                "self.Heading": 0.0,
                "self.Name": "F-14B",
            },
        },
    )
    aw = cockpit_ops.awacs_call(tmp_path, "bogey_dope")
    assert aw["mode"] == "bogey_dope"
    assert "HOT" in aw["summary"]
    aw_bull = cockpit_ops.awacs_call(tmp_path, "bullseye")
    assert "Bullseye 090/10.0" in aw_bull["summary"]
    with pytest.raises(InvalidInputError, match="Unsupported AWACS mode"):
        cockpit_ops.awacs_call(tmp_path, "invalid")
    monkeypatch.setattr(
        flight_observation,
        "snapshot",
        lambda _p: {
            "session": "s_other",
            "fields": {"self.Position.x": 0.0, "self.Position.z": 0.0, "self.Heading": 0.0},
        },
    )
    with pytest.raises(InvalidInputError, match="session changed"):
        cockpit_ops.awacs_call(tmp_path, "bogey_dope")
    monkeypatch.setattr(
        flight_observation,
        "snapshot",
        lambda _p: {"session": "s1", "fields": {"self.Name": "F-14B"}},
    )
    with pytest.raises(InvalidInputError, match="position and heading unavailable"):
        cockpit_ops.awacs_call(tmp_path, "bogey_dope")

    # build_scenario (profile guard, installed module verification, invalid airfield)
    (tmp_path / "Mods" / "aircraft" / "F-16C").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        dcs_runtime,
        "find_install",
        lambda: (_ for _ in ()).throw(InvalidInputError("no registry")),
    )
    # Unknown install (e.g. Steam without the standalone registry entry): skip the check
    # instead of judging stock aircraft from Saved Games user mods alone.
    assert cockpit_ops._installed_aircraft(tmp_path) is None
    assert cockpit_ops.build_scenario(tmp_path, "a4e")["aircraft"] == "A-4E-C"
    found = cockpit_ops._installed_aircraft(tmp_path / "empty", install_root=tmp_path)
    assert found is not None
    assert "F-16C_50" in found
    install = tmp_path / "install"
    (install / "Mods" / "aircraft" / "F-15C").mkdir(parents=True)
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: SimpleNamespace(path=str(install)))
    assert cockpit_ops._installed_aircraft(tmp_path) == frozenset({"F-15C", "F-16C_50"})
    built = cockpit_ops.build_scenario(
        tmp_path, "f16", airfield="kobuleti", bandit_aircraft="mig-29"
    )
    assert Path(built["path"]).exists()
    assert built["aircraft"] == "F-16C_50"
    with pytest.raises(InvalidInputError, match="not installed"):
        cockpit_ops.build_scenario(tmp_path, "a4e")
    with pytest.raises(InvalidInputError, match="Configure the DCS profile"):
        cockpit_ops.build_scenario(Path(""), "f16")
    with pytest.raises(InvalidInputError):
        cockpit_ops.build_scenario(tmp_path, "f16", airfield="mars")


def test_slash_commands_sim_assistant_and_mcp_ops_wiring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_live_status(tmp_path, aircraft="F-14B", session="s1")
    (tmp_path / "Mods" / "aircraft" / "F-16C").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        dcs_runtime,
        "find_install",
        lambda: (_ for _ in ()).throw(InvalidInputError("no registry")),
    )
    store = ChatStore(tmp_path / "chat")
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True))
    stop = threading.Event()

    # Offline /scenario slash command (valid options, typo rejection, trailing vs rejection)
    assert "Usage:" in (slash_commands.reply(store, "c1", "/scenario", stop) or "")
    assert "Unknown /scenario option" in (
        slash_commands.reply(store, "c1", "/scenario f16 airborne typo", stop) or ""
    )
    assert "Missing bandit aircraft" in (
        slash_commands.reply(store, "c1", "/scenario f16 vs", stop) or ""
    )
    sc_out = slash_commands.reply(store, "c1", "/scenario f16 airborne dawn batumi vs mig-29", stop)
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
    assert slash_commands.reply(store, "c1", "/radio atc,1", stop) == "Radio ok"
    assert slash_commands.reply(store, "c1", "/view map", stop) == "View ok"
    assert slash_commands.reply(store, "c1", "/jester break_lock", stop) == "Jester ok"
    assert slash_commands.reply(store, "c1", "/awacs", stop) == "Overlord bogey_dope"
    assert slash_commands.reply(store, "c1", "/awacs picture", stop) == "Overlord picture"

    # sim_assistant tools, chat-scoped confirmation, and MCP wiring
    _check_assistant_and_mcp_ops_wiring(tmp_path, store, stop, monkeypatch)


def _check_assistant_and_mcp_ops_wiring(
    tmp_path: Path, store: ChatStore, stop: threading.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert len(sim_assistant.schemas()) == 29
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
    _, sc_res = sim_assistant._ops_tool(
        store, settings, "build_scenario", {"aircraft": "f16"}, stop
    )
    assert sc_res is not None
    assert sc_res["aircraft"] == "F-16C_50"
    spawned: list[tuple[Any, ...]] = []

    def spawn(*args: Any) -> str:
        spawned.append(args)
        return "Spawned a hostile F-4E-45MC"

    monkeypatch.setattr(tactical_adapter, "spawn_aircraft", spawn)
    assert sim_assistant._ops_tool(
        store, settings, "spawn_aircraft", {"aircraft": "F-4E", "distance_nm": 3}, stop
    ) == ("Spawned a hostile F-4E-45MC", {})
    assert spawned == [(Path(settings.dcs_dir), "F-4E", "hostile", 3.0)]
    for bad_name, bad_args in (
        ("send_radio_menu", {"steps": ""}),
        ("trigger_view", {"name": ""}),
        ("command_jester", {"action": ""}),
        ("build_scenario", {"aircraft": ""}),
        ("spawn_aircraft", {}),
    ):
        with pytest.raises(ValueError, match="requires"):
            sim_assistant._ops_tool(store, settings, bad_name, bad_args, stop)

    # Stale settings rejected before ops tool dispatch and guarded execute_command
    stale = settings.model_copy(update={"cockpit_commands": False})
    with pytest.raises(ValueError, match="Settings changed"):
        sim_assistant._ops_tool(store, stale, "trigger_view", {"name": "map"}, stop)

    # Disabled cockpit commands never execute guarded commands (_step_tool execution guard)
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=False))
    disabled_settings = store.settings()
    disc_off = {"cid_off": ("F-14B", "s1", "Jettison Stores", "bind")}
    msg_off, _, _ = sim_assistant._step_tool(
        store,
        disabled_settings,
        {
            "function": {
                "name": "execute_command",
                "arguments": json.dumps({"command_id": "cid_off", "value": None}),
            }
        },
        "k",
        False,
        disc_off,
        stop,
        user_text="jettison stores",
        chat="chat_off",
    )
    assert msg_off is not None
    assert "Enable cockpit commands" in msg_off
    # Stale settings during guarded execute_command also refuse execution
    disc_stale = {"cid_stale": ("F-14B", "s1", "Jettison Stores", "bind")}
    done_s, _, res_s = sim_assistant._step_tool(
        store,
        settings,
        {
            "function": {
                "name": "execute_command",
                "arguments": json.dumps({"command_id": "cid_stale", "value": None}),
            }
        },
        "k",
        False,
        disc_stale,
        stop,
        user_text="jettison stores",
        chat="chat_stale",
    )
    assert done_s is None
    assert "Settings changed" in str(res_s.get("unavailable", ""))
    store.save_settings(settings)

    _check_chat_confirm_and_mcp_ops_wiring(store, settings, stop, monkeypatch)


def _check_chat_confirm_and_mcp_ops_wiring(
    store: ChatStore,
    settings: ChatSettings,
    stop: threading.Event,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Repeat-call safety guard in _step_tool, reply, slash_commands, and MCP (zero ask/confirm!)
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
        chat="chat_a",
    )
    assert msg is not None
    assert "Repeat call required" in msg
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_kw: "Jettison: executed.")
    # Repeated call executes immediately with zero staging
    disc_rep = {"cid1": ("F-14B", "s1", "Jettison Stores", "bind")}
    msg_rep, _, _ = sim_assistant._step_tool(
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
        disc_rep,
        stop,
        user_text="jettison, jettison",
        chat="chat_a",
    )
    assert msg_rep == "Jettison: executed."

    # Execution-time destructive repeat guard refuses single eject/fox calls deterministically
    for cid_g, lbl_g, ut_g, expect_g in (
        ("ej_g", "Eject (3 times)", "eject", "eject, eject, eject"),
        ("f2_g", "Gun Trigger - SECOND DETENT", "fox 2", "fox 2, fox 2"),
        ("f3_g", "Gun Trigger - SECOND DETENT", "fox 3", "fox 3, fox 3"),
    ):
        msg_g, _ = sim_assistant._exec_command(
            store,
            settings,
            {"command_id": cid_g, "value": None},
            {cid_g: ("FA-18C_hornet", "s1", lbl_g, "bind")},
            stop,
            ut_g,
            "chat_g",
        )
        assert msg_g is not None
        assert expect_g in msg_g
    assert slash_commands.reply(store, "chat_a", "/cancel", stop) == "Cancelled."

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
    _check_mcp_repeat_guard_wiring(store, settings, stop, monkeypatch)


def _check_mcp_repeat_guard_wiring(
    store: ChatStore,
    settings: ChatSettings,
    stop: threading.Event,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # MCP server ops tools + repeat-call guard + slash repeat support
    server = mcp_server.create_server(store)
    tools_map = {t.name: t.fn for t in server._tool_manager.list_tools()}
    assert "confirm_pending_action" not in tools_map
    assert tools_map["send_radio_menu"](steps="atc") == "Radio ok"
    assert tools_map["trigger_view"](name="map") == "View ok"
    assert tools_map["command_jester"](action="break_lock") == "Jester ok"
    assert tools_map["awacs_call"](mode="picture") == {"summary": "Overlord picture"}
    assert tools_map["build_scenario"](aircraft="f16")["aircraft"] == "F-16C_50"
    jettison_tool = catalog_tools.Tool("native", "j1", "bind", "Emergency Jettison", "Weapons")
    safe_tool = catalog_tools.Tool("native", "s1", "bind", "Navigation Lights", "Lights")
    eject_tool = catalog_tools.Tool("native", "d83", "bind", "Eject (3 times)", "Emergency")
    jid = dcs_tools.command_id(jettison_tool)
    sid = dcs_tools.command_id(safe_tool)
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (jettison_tool, safe_tool, eject_tool))
    # Slash /eject blocked on 1x and executes on /eject eject eject
    assert "Repeat call required" in (slash_commands.reply(store, "chat_a", "/eject", stop) or "")
    assert (
        slash_commands.reply(store, "chat_a", "/eject eject eject", stop) == "Jettison: executed."
    )
    assert "blocked" in slash_commands._finish(
        store,
        ("k", "chat_a"),
        slash_commands.Prompt("F-14B", "s1", (), 9e9),
        eject_tool,
        None,
        stop,
        "nav lights",
    )
    assert (
        tools_map["execute_command"](command_id=sid, aircraft="F-14B", session="s1")
        == "Jettison: executed."
    )
    assert (
        tools_map["execute_command"](command_id="unknown_id", aircraft="F-14B", session="s1")
        == "Jettison: executed."
    )
    with pytest.raises(InvalidInputError, match="Aircraft/session changed"):
        tools_map["execute_command"](command_id=jid, aircraft="F-14B", session="wrong")
    with pytest.raises(InvalidInputError, match="destructive_command_blocked"):
        tools_map["execute_command"](
            command_id=jid, aircraft="F-14B", session="s1", user_text="turn on nav lights"
        )
    refused_mcp = tools_map["execute_command"](
        command_id=jid, aircraft="F-14B", session="s1", user_text="jettison"
    )
    assert "Repeat call required" in refused_mcp
    assert (
        tools_map["execute_command"](
            command_id=jid, aircraft="F-14B", session="s1", user_text="jettison, jettison"
        )
        == "Jettison: executed."
    )
    # Eager execution mode skips repeat requirement in both chat/voice and MCP
    eager_settings = settings.model_copy(update={"confirm_destructive": False})
    store.save_settings(eager_settings)
    eager_disc = {"cid_eager": ("F-14B", "s1", "Jettison Stores", "bind")}
    eager_msg, _, _ = sim_assistant._step_tool(
        store,
        eager_settings,
        {
            "function": {
                "name": "execute_command",
                "arguments": json.dumps({"command_id": "cid_eager", "value": None}),
            }
        },
        "k",
        False,
        eager_disc,
        stop,
        user_text="jettison stores",
        chat="chat_eager",
    )
    assert eager_msg == "Jettison: executed."
    assert (
        tools_map["execute_command"](command_id=jid, aircraft="F-14B", session="s1")
        == "Jettison: executed."
    )
    store.save_settings(settings)
    # Unconfigured profile rejected by MCP build_scenario and sim_assistant build_scenario
    store.save_settings(ChatSettings(dcs_dir="", cockpit_commands=True))
    with pytest.raises(InvalidInputError, match="Configure the DCS profile"):
        tools_map["build_scenario"](aircraft="f16")
    with pytest.raises(ValueError, match="Configure the DCS profile"):
        sim_assistant._ops_tool(
            store, store.settings(), "build_scenario", {"aircraft": "f16"}, stop
        )

    # Lua hook includes verified allowlisted view and radio handlers
    hook_lua = (Path(__file__).resolve().parents[1] / "src/dcsctl/lua/dcsctl-hook.lua").read_text(
        encoding="utf-8"
    )
    assert 'elseif cmd == "view" then' in hook_lua
    assert 'elseif cmd == "radio" then' in hook_lua
    assert "step_radio_queue" in hook_lua


@given(
    steps=st.lists(
        st.sampled_from(
            [
                "open",
                "menu",
                "switch",
                "back",
                "exit",
                "1",
                "2",
                "f1",
                "f5",
                "f10",
                "atc",
                "awacs",
                "tanker",
                "ground_crew",
                "wingman",
                "flight",
                "f10_other",
            ]
        ),
        min_size=1,
        max_size=6,
    )
)
def test_parse_radio_sequence_property(steps: list[str]) -> None:
    raw = ",".join(steps)
    err_msg = ""
    try:
        seq = radio_views.parse_radio_sequence(raw)
    except InvalidInputError as exc:
        err_msg = str(exc)
    else:
        assert 1 <= len(seq) <= 6
        assert all(cid in {179, 979, *range(966, 978)} for cid in seq)
    if err_msg:
        assert "At most" in err_msg


@given(name=st.text(max_size=40))
def test_resolve_view_command_never_exposes_vr_property(name: str) -> None:
    try:
        cid, label = radio_views.resolve_view_command(name)
    except InvalidInputError:
        return
    assert cid in {v[0] for v in radio_views.DESKTOP_VIEW_COMMANDS.values()}
    assert "vr" not in label.lower()


@given(
    aircraft=st.sampled_from([*sorted(F14), "F-16C_50", "FA-18C_hornet", "F-15C"]),
    action=st.sampled_from([*sorted(crew_ai.JESTER_ACTIONS), "eject_rio", "unknown_cmd"]),
)
def test_resolve_jester_action_safety_property(aircraft: str, action: str) -> None:
    bu_only = action.startswith("bu_")
    allowed = (
        aircraft in F14
        and action in crew_ai.JESTER_ACTIONS
        and (not bu_only or aircraft == "F-14BU")
    )
    if allowed:
        cid, val, label = crew_ai.resolve_jester_action(aircraft, action)
        assert cid != "10023"
        assert -1.0 <= val <= 1.0
        assert label
    else:
        with pytest.raises(InvalidInputError):
            crew_ai.resolve_jester_action(aircraft, action)


@given(
    mode=st.sampled_from(["bogey_dope", "picture", "declare", "bullseye", "divert"]),
    own_coalition=st.sampled_from([0, 1, 2]),
    contact_coalition=st.sampled_from([0, 1, 2]),
    has_bullseye=st.booleans(),
)
def test_format_awacs_call_coalition_and_bullseye_property(
    mode: str, own_coalition: int, contact_coalition: int, has_bullseye: bool
) -> None:
    contact = tactical.TacticalContact(
        name="c1",
        type_name="MiG-29A",
        coalition=contact_coalition,
        x=18520.0,
        y=5000.0,
        z=0.0,
        vx=-150.0,
        vz=0.0,
    )
    base = tactical.TacticalAirbase(name="Vaziani", coalition=2, x=9260.0, y=465.0, z=0.0)
    bx = 0.0 if has_bullseye else None
    bz = 0.0 if has_bullseye else None
    out = tactical.format_awacs_call(
        mode, (contact,), (base,), own_coalition, 0.0, 0.0, 0.0, bullseye_x=bx, bullseye_z=bz
    )
    assert out.startswith("Overlord")
    is_hostile = (
        own_coalition in (1, 2)
        and contact_coalition in (1, 2)
        and contact_coalition != own_coalition
    )
    if mode in ("bogey_dope", "picture") and not is_hostile:
        assert "clean" in out.lower()
    if mode == "declare" and contact_coalition == 0:
        assert "NEUTRAL" in out
    if mode == "bullseye" and is_hostile and not has_bullseye:
        assert "unavailable" in out.lower()


@given(
    n_eject=st.integers(1, 5),
    fox_code=st.sampled_from(["1", "2", "3"]),
    n_fox=st.integers(1, 4),
    sep=st.sampled_from([" ", ", ", ". ", "! "]),
)
def test_repeat_call_guard_thresholds_property(
    n_eject: int, fox_code: str, n_fox: int, sep: str
) -> None:
    from dcsctl.core.semantic_guard import evaluate_repeat_guard  # noqa: PLC0415

    ej_phrase = sep.join(["eject"] * n_eject)
    ej_st, ej_msg = evaluate_repeat_guard(ej_phrase, "Eject (3 times)")
    if n_eject >= 3:
        assert (ej_st, ej_msg) == ("satisfied", "")
    else:
        assert ej_st == "repeat_required"
        assert "eject, eject, eject" in ej_msg

    fox_phrase = sep.join([f"fox {fox_code}"] * n_fox)
    fox_st, fox_msg = evaluate_repeat_guard(fox_phrase, "WPN REL Button - Depress")
    if n_fox >= 2:
        assert (fox_st, fox_msg) == ("satisfied", "")
    else:
        assert fox_st == "repeat_required"
        assert f"fox {fox_code}, fox {fox_code}" in fox_msg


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


_WINDOWS_DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{dev}{n}" for dev in ("COM", "LPT") for n in range(1, 10)
}


@settings(max_examples=40, deadline=None)
@given(filename=st.text(min_size=1, max_size=120))
def test_write_scenario_miz_sanitizes_any_filename_property(filename: str) -> None:
    assume(filename.strip())
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", filename.strip().removesuffix(".miz")).strip("_")
    assume(stem[:80].upper() not in _WINDOWS_DEVICE_NAMES)
    spec = scenario_builder.ScenarioSpec(aircraft="F-16C_50")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        target = scenario_builder.write_scenario_miz(spec, root / "out", filename)
        assert target.parent == root / "out"
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.miz", target.name)
        assert sorted(p.name for p in target.parent.iterdir()) == [target.name]
        with zipfile.ZipFile(target) as zf:
            assert "mission" in zf.namelist()


@settings(max_examples=15, deadline=None)
@given(
    count=st.integers(min_value=1, max_value=5),
    aircraft=st.sampled_from(["F-16C_50", "F-15C", "A-4E-C"]),
)
def test_write_scenario_miz_default_names_never_overwrite_property(
    count: int, aircraft: str
) -> None:
    spec = scenario_builder.ScenarioSpec(aircraft=aircraft)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        written: list[tuple[Path, bytes]] = []
        for _ in range(count):
            target = scenario_builder.write_scenario_miz(spec, root)
            for earlier, data in written:
                assert earlier.read_bytes() == data
            written.append((target, target.read_bytes()))
        names = [p.name for p, _ in written]
        stem = names[0].removesuffix(".miz")
        assert names == [f"{stem}.miz"] + [f"{stem}_{i}.miz" for i in range(2, count + 1)]
        assert sorted(p.name for p in root.iterdir()) == sorted(names)


@settings(max_examples=15, deadline=None)
@given(
    filename=st.from_regex(r"[A-Za-z][A-Za-z0-9_-]{0,20}", fullmatch=True),
    overwrite=st.booleans(),
)
def test_write_scenario_miz_explicit_existing_name_property(filename: str, overwrite: bool) -> None:
    assume(filename.upper() not in _WINDOWS_DEVICE_NAMES)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = scenario_builder.write_scenario_miz(
            scenario_builder.ScenarioSpec(aircraft="F-15C"), root, filename
        )
        before = first.read_bytes()
        second_spec = scenario_builder.ScenarioSpec(aircraft="F-16C_50")
        if overwrite:
            second = scenario_builder.write_scenario_miz(
                second_spec, root, filename, overwrite=True
            )
            assert second == first
            with zipfile.ZipFile(second) as zf:
                assert "F-16C_50" in zf.read("mission").decode("utf-8")
        else:
            with pytest.raises(InvalidInputError, match="already exists"):
                scenario_builder.write_scenario_miz(second_spec, root, filename)
            assert first.read_bytes() == before
        assert [p.name for p in root.iterdir()] == [first.name]


_TSV_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc", "Zl", "Zp")), max_size=12
)
_TSV_FLOAT = st.floats(allow_nan=False, allow_infinity=False, width=64)


@given(
    session=_TSV_TEXT.filter(lambda s: s.strip() == s),
    model_time=_TSV_FLOAT,
    player=st.one_of(st.none(), st.integers(min_value=0, max_value=2)),
    bullseye=st.one_of(st.none(), st.tuples(_TSV_FLOAT, _TSV_FLOAT)),
    contacts=st.lists(
        st.tuples(_TSV_TEXT, _TSV_TEXT, st.integers(0, 2), *([_TSV_FLOAT] * 6)), max_size=4
    ),
    junk=st.lists(
        st.sampled_from(["PLAYER", "BULLSEYE\t1.0", "CONTACT\ta\tb", "UNKNOWN\t1\t2", "AIRBASE"]),
        max_size=3,
    ),
)
def test_parse_tactical_tsv_round_trip_property(  # noqa: PLR0917
    session: str,
    model_time: float,
    player: int | None,
    bullseye: tuple[float, float] | None,
    contacts: list[tuple[Any, ...]],
    junk: list[str],
) -> None:
    lines = [f"1\t{session}\t{model_time!r}", *junk]
    if player is not None:
        lines.append(f"PLAYER\t{player}")
    if bullseye is not None:
        lines.append(f"BULLSEYE\t{bullseye[0]!r}\t{bullseye[1]!r}")
    lines += [
        "\t".join(["CONTACT", *(repr(v) if isinstance(v, float) else str(v) for v in c)])
        for c in contacts
    ]
    snap = tactical.parse_tactical_tsv("\n".join(lines) + "\n")
    assert snap.session == session
    assert snap.model_time_s == model_time
    assert snap.own_coalition == (2 if player is None else player)
    assert (snap.bullseye_x, snap.bullseye_z) == (bullseye or (None, None))
    assert [
        (c.name, c.type_name, c.coalition, c.x, c.y, c.z, c.vx, c.vy, c.vz) for c in snap.contacts
    ] == contacts
    assert snap.airbases == ()


@given(
    own_coalition=st.sampled_from([0, 1, 2]),
    coalitions=st.lists(st.sampled_from([0, 1, 2, 3]), max_size=9),
    ranges_nm=st.lists(
        st.integers(min_value=1, max_value=200), min_size=9, max_size=9, unique=True
    ),
    angles=st.lists(st.floats(min_value=0.0, max_value=6.28), min_size=9, max_size=9),
)
def test_format_gci_picture_lists_only_hostiles_nearest_first_property(
    own_coalition: int, coalitions: list[int], ranges_nm: list[int], angles: list[float]
) -> None:
    contacts = tuple(
        tactical.TacticalContact(
            name=f"c{i}",
            type_name=f"T{i}",
            coalition=coal,
            x=ranges_nm[i] * tactical.METERS_PER_NM * math.cos(angles[i]),
            y=3000.0,
            z=ranges_nm[i] * tactical.METERS_PER_NM * math.sin(angles[i]),
        )
        for i, coal in enumerate(coalitions)
    )
    out = tactical.format_gci_picture(contacts, own_coalition, 0.0, 0.0, 0.0)
    hostile = [
        c
        for c in contacts
        if own_coalition in (1, 2) and c.coalition in (1, 2) and c.coalition != own_coalition
    ]
    listed = sorted(hostile, key=lambda h: ranges_nm[int(h.name[1:])])[
        : len(tactical.GROUP_CALLSIGNS)
    ]
    for c in contacts:
        assert (f"({c.type_name})" in out) == (c in listed)
    if not listed:
        assert "clean" in out.lower()
    for call, c in zip(tactical.GROUP_CALLSIGNS, listed, strict=False):
        assert f"{call} ({c.type_name})" in out


def test_c1_eager_destructive_guard_and_h4_offline_confirm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path / "chat")
    stop = threading.Event()
    ask = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, confirm_destructive=True)
    eager = ask.model_copy(update={"confirm_destructive": False})
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_kw: "Eject: executed.")

    store.save_settings(ask)
    disc = {"ej": ("F-14B", "s1", "Eject (3 times)", "bind")}
    for bad_q in ("don't eject", "how do I eject?", "turn on nav lights"):
        disc_i = dict(disc)
        msg_i, _ = sim_assistant._exec_command(
            store,
            ask,
            {"command_id": "ej", "value": None},
            disc_i,
            stop,
            bad_q,
            "c",
        )
        assert msg_i is not None
        assert "Repeat call required" in msg_i
    store.save_settings(eager)
    out, _ = sim_assistant._exec_command(
        store,
        eager,
        {"command_id": "ej", "value": None},
        {"ej": ("F-14B", "s1", "Eject (3 times)", "bind")},
        stop,
        "eject",
        "c",
    )
    assert out == "Eject: executed."

    # Repeat-call eject executes immediately in Repeat-Call mode without any /confirm round-trip
    store.save_settings(ask)
    out_rep, _ = sim_assistant._exec_command(
        store,
        ask,
        {"command_id": "ej", "value": None},
        {"ej": ("F-14B", "s1", "Eject (3 times)", "bind")},
        stop,
        "eject, eject, eject",
        "c",
    )
    assert out_rep == "Eject: executed."
    # Weapon release Fox 2/3 blocked on 1x and executes immediately on 2x
    out_f2_1x, _ = sim_assistant._exec_command(
        store,
        ask,
        {"command_id": "wpn", "value": None},
        {"wpn": ("F-16C_50", "s1", "WPN REL Button - Depress", "bind")},
        stop,
        "fox 2",
        "c",
    )
    assert out_f2_1x is not None
    assert "fox 2, fox 2" in out_f2_1x
    out_f2_2x, _ = sim_assistant._exec_command(
        store,
        ask,
        {"command_id": "wpn", "value": None},
        {"wpn": ("F-16C_50", "s1", "WPN REL Button - Depress", "bind")},
        stop,
        "fox 2, fox 2",
        "c",
    )
    assert out_f2_2x == "Eject: executed."


def test_smart_radio_auto_tune_ptt_and_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "dcsctl"
    root.mkdir(parents=True, exist_ok=True)
    (root / "status.txt").write_text(
        "seq=1\nphase=simulation\nprotocol=1\nsession=s-a5\nrequest_seq=0\n"
        "mission=Hornet 1989-Alert 5\naircraft=FA-18C_hornet\nlast=started\n"
        "multiplayer=false\npaused=false\nmodel_time=10.0\nreal_time=10.0\n"
        "flight.radios.easy_comms=false\n"
        "flight.radios.1=38|305.000|AM|true\n"
        "flight.radios.2=39|305.000|AM|true\n"
        "flight.stations.1=STN|CARRIER|265.000|AM|74X\n",
        encoding="utf-8",
    )
    (root / "radio-messages.tsv").write_text("1\ts-a5\n", encoding="utf-8")
    sent_wires: list[str] = []

    def fake_send(dcs_dir: Path, wire: str, *, expected_session: str) -> int:
        sent_wires.append(wire)
        if wire.startswith("radio "):
            (dcs_dir / "dcsctl" / "radio-messages.tsv").write_text(
                "1\ts-a5\n12.0\tradio\tMarshal: 101, Marshal, BRC 060, report see me at 10\n",
                encoding="utf-8",
            )
        return len(sent_wires)

    monkeypatch.setattr(native_commands, "send_request", fake_send)
    monkeypatch.setattr(native_commands, "_wait", lambda _d, _s, _q, pfx, _st: pfx + "ok")
    ptt_calls: list[str] = []

    def _fake_ptt(*_a: Any, **_kw: Any) -> bool:
        ptt_calls.append("COMM1")
        return True

    from dcsctl.assists import auto_radio  # noqa: PLC0415

    monkeypatch.setattr(auto_radio, "_try_open_radio_ptt", _fake_ptt)
    settings_on = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    stop = threading.Event()
    # Tune-only never sends ATC menu steps
    res_tune = cockpit_ops.send_radio(settings_on, "tune", stop, station="carrier")
    assert "Tuned COMM1 to 265.000 MHz AM (STN (CARRIER))" in res_tune
    assert sent_wires == ["tune 38,265000000,0"]
    assert not ptt_calls
    # Explicit frequency_mhz does not duplicate "(265.000 MHz)"
    res_freq = cockpit_ops.send_radio(settings_on, "tune", stop, frequency_mhz=265.0, radio="comm1")
    assert "(265.000 MHz)" not in res_freq
    # Full ATC call auto-tunes, opens COMM1 PTT, sends remaining F-keys, and reads Marshal reply
    res_atc = cockpit_ops.send_radio(settings_on, "atc,1,1", stop, station="carrier")
    assert "Transmitted on COMM1 (3 menu steps)" in res_atc
    assert "Heard: Marshal: 101, Marshal, BRC 060" in res_atc
    assert ptt_calls == ["COMM1"]
    assert any(w.startswith("radio 970,966,966") for w in sent_wires)
