# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for env_config, capabilities, Flight Engineer, Chuck's workflows, grid, and spend."""

from __future__ import annotations

import os
import subprocess
import threading
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from dcsctl import flight_engineer_flow, grid_matrix_flow
from dcsctl.adapters import (
    auto_cms,
    chat_ui,
    dcs_tools,
    flight_engineer,
    launcher,
    mcp_server,
    sim_assistant,
    sim_registry,
    slash_commands,
    trace_store,
)
from dcsctl.adapters.catalog_tools import Tool
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.aircraft_modules import SUPPORTED, capabilities_for_aircraft
from dcsctl.core.assists import FlightContext, format_flight_context, parse_dcs_flight_state
from dcsctl.core.chat import ChatSettings
from dcsctl.core.env_config import load_dotenv, parse_dotenv, parse_steam_library_paths
from dcsctl.core.errors import DcsctlError, InvalidInputError
from dcsctl.core.flight_engineer import (
    EngineAssistDecision,
    EngineAssistProfile,
    decide_engine_assist,
    normalize_power_mode,
    plan_power_mode,
)
from dcsctl.core.mission_corpus import (
    build_coverage_grid,
    summarize_coverage_grid,
)
from dcsctl.core.semantic_guard import check_command_semantics, is_mechanical_lock_mismatch
from dcsctl.core.workflows import PROTOCOL_NOTE, find_workflow_spec, list_workflow_specs
from dcsctl.sims import SIM_INSTALL_SPECS, discover_sim_install
from dcsctl.sims.bms import BmsSimPlugin
from dcsctl.sims.nuclear_option import NuclearOptionPlugin


def test_env_config_and_portable_sim_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parsed = parse_dotenv(
        "# comment\n"
        "\n"
        'export FOO="bar"\n'
        "SINGLE='baz'\n"
        "INLINE=val # trailing comment\n"
        "INVALID_LINE\n"
        "123BAD=nope\n"
    )
    assert parsed == {"FOO": "bar", "SINGLE": "baz", "INLINE": "val"}

    missing = tmp_path / "missing.env"
    assert load_dotenv(missing) == {}

    env_file = tmp_path / ".env"
    env_file.write_text(
        "JOKER_NEW_VAR=alpha\nJOKER_EXISTING=override\nEMPTY_VAR=\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("JOKER_NEW_VAR", raising=False)
    monkeypatch.setenv("JOKER_EXISTING", "keep")
    loaded = load_dotenv(env_file)
    assert loaded == {"JOKER_NEW_VAR": "alpha"}
    assert os.environ["JOKER_NEW_VAR"] == "alpha"
    assert os.environ["JOKER_EXISTING"] == "keep"

    monkeypatch.setattr(Path, "read_text", MagicMock(side_effect=OSError("locked")))
    assert load_dotenv(env_file) == {}
    monkeypatch.undo()

    vdf = '"path"\t"C:\\\\Steam"\n"path"\t"C:\\\\Steam"\n"path"\t""\n"path"\t"G:\\\\Games"\n'
    libs = parse_steam_library_paths(vdf)
    assert libs == (Path(r"C:\Steam"), Path(r"G:\Games"))

    monkeypatch.setenv("DCS_PROFILE_DIR", str(tmp_path / "env_dcs"))
    assert launcher.resolve_profile(None, "") == tmp_path / "env_dcs"
    monkeypatch.delenv("DCS_PROFILE_DIR", raising=False)

    assert discover_sim_install("dcs") is None
    bms_dir = tmp_path / "bms_env"
    (bms_dir / "User" / "Config").mkdir(parents=True)
    monkeypatch.setenv("FALCON_BMS_DIR", str(bms_dir))
    assert discover_sim_install("bms") == bms_dir
    monkeypatch.delenv("FALCON_BMS_DIR", raising=False)

    os_dir = tmp_path / "bms_os"
    (os_dir / "User" / "Config").mkdir(parents=True)
    monkeypatch.setattr("dcsctl.sims._os_sim_candidates", lambda _s: [tmp_path / "nope", os_dir])
    assert discover_sim_install("bms") == os_dir

    monkeypatch.setattr("dcsctl.sims._os_sim_candidates", lambda _s: [])
    assert discover_sim_install("bms", specs={"bms": ((str(os_dir), "User/Config"),)}) == os_dir
    assert (
        discover_sim_install("bms", specs={"bms": ((str(tmp_path / "none"), "User/Config"),)})
        is None
    )
    assert discover_sim_install("bms", search_dirs=(tmp_path / "none", os_dir)) == os_dir
    assert discover_sim_install("bms", search_dirs=(tmp_path / "none",)) is None
    assert "bms" in SIM_INSTALL_SPECS


def test_capabilities_energy_telemetry_and_mechanical_lock_guard() -> None:
    for ac in SUPPORTED:
        caps = capabilities_for_aircraft(ac)
        assert caps.aa_radar in ("bvr", "wvr", "none")

    assert capabilities_for_aircraft("P-51D").is_warbird is True
    assert capabilities_for_aircraft("P-51D").aa_radar == "none"
    assert capabilities_for_aircraft("TF-51D").armed is False
    assert capabilities_for_aircraft("F-5E-3_FC").aa_radar == "wvr"
    assert capabilities_for_aircraft("A-4E-C").carrier_capable is True
    assert capabilities_for_aircraft("A-4E-C").aa_radar == "none"
    assert capabilities_for_aircraft("A-10A").aar_type == "boom"
    assert capabilities_for_aircraft("Su-25T").aar_type == "none"
    assert capabilities_for_aircraft("F-15C").ag_capable is False
    assert capabilities_for_aircraft("F-16C_50").aar_type == "boom"
    assert capabilities_for_aircraft("Su-33").carrier_capable is True
    assert capabilities_for_aircraft("Su-27").aa_radar == "bvr"

    ctx = parse_dcs_flight_state(
        {
            "aircraft": "P-51D",
            "session": "s1",
            "flight.ias_mps": "120",
            "flight.altitude_agl_m": "1000",
            "flight.aoa_raw": "0.2",
            "flight.mach": "0.42",
            "flight.accel.y": "3.4",
            "flight.engine.RPM.left": "2700",
            "flight.engine.RPM.right": "2650",
            "flight.engine.fuel_internal": "500",
            "flight.engine.Temperature.left": "116",
        }
    )
    assert ctx.mach == pytest.approx(0.42)
    assert ctx.g_load == pytest.approx(3.4)
    assert ctx.rpm_pct == pytest.approx(2700.0)
    assert ctx.coolant_temp_c == pytest.approx(116.0)
    rendered = format_flight_context(ctx.model_copy(update={"oil_temp_c": 82.0}))
    assert "3.4G" in rendered
    assert "M0.42" in rendered
    assert "RPM 2700" in rendered
    assert "temp 116C" in rendered
    assert "oil 82C" in rendered
    assert "K-14" in rendered

    assert is_mechanical_lock_mismatch("lock him up", "Lock Throttle") == "mechanical_lock_mismatch"
    assert is_mechanical_lock_mismatch("lock the bandit", "Lock Throttle") == (
        "mechanical_lock_mismatch"
    )
    assert is_mechanical_lock_mismatch("lock onto him.", "Gun fire") == "lock_weapon_fire_mismatch"
    assert (
        is_mechanical_lock_mismatch("lock him up", "Throttle Designator Controller - Depress") == ""
    )
    prop_lock = is_mechanical_lock_mismatch("lock that guy", "Lock Propeller & Mixture")
    assert prop_lock == "mechanical_lock_mismatch"
    assert is_mechanical_lock_mismatch("lock throttle", "Lock Throttle") == ""
    assert is_mechanical_lock_mismatch("lock him up", "Target Lock") == ""
    sem = check_command_semantics("lock him up", "Lock Throttle", "set_state")
    assert sem == "mechanical_lock_mismatch"
    assert "fuel 500 kg" in rendered
    bms_rendered = format_flight_context(
        FlightContext(sim="bms", aircraft="F-16C_50", fuel_internal=4000.0)
    )
    assert "fuel 4000 lb" in bms_rendered


def test_semantic_lock_and_on_off_direction_guards() -> None:
    assert (
        is_mechanical_lock_mismatch("break lock", "GEAR: Emergency Gear Handle Unlock")
        == "mechanical_lock_mismatch"
    )
    assert is_mechanical_lock_mismatch("break lock", "Select") == "break_lock_opposite_control"
    assert (
        is_mechanical_lock_mismatch("break lock", "STICK: TMS Up") == "break_lock_opposite_control"
    )
    assert is_mechanical_lock_mismatch("break lock", "Cancel") == ""
    assert is_mechanical_lock_mismatch("break lock", "STICK: TMS Down") == ""
    assert (
        is_mechanical_lock_mismatch("lock him up", "Master Armament", "A-4E-C")
        == "non_radar_aircraft_lock_blocked"
    )
    assert (
        is_mechanical_lock_mismatch("lock him up", "Master Arm Switch", "FA-18C_hornet")
        == "mechanical_lock_mismatch"
    )
    assert (
        is_mechanical_lock_mismatch("go hot and lock him up", "Master Arm Switch", "FA-18C_hornet")
        == ""
    )
    assert is_mechanical_lock_mismatch("lock him up", "Target Lock", "F-16C_50") == ""
    assert (
        check_command_semantics("drop the tailhook", "Arresting Hook Handle - UP", "bind")
        == "opposite_direction"
    )
    assert check_command_semantics("drop flares", "STICK: CMS Up", "keybind") == ""
    assert check_command_semantics("drop flares", "DISPENSER Switch - Up", "bind") == ""
    assert (
        check_command_semantics("turn on master arm", "MASTER ARM Switch - OFF", "bind")
        == "opposite_direction"
    )
    assert check_command_semantics("turn on jato arm", "JATO ARM-OFF Switch", "set_state") == ""
    assert (
        check_command_semantics(
            "turn on navigation lights", "Navigation Lights Switch - OFF", "bind"
        )
        == "opposite_direction"
    )
    assert (
        check_command_semantics(
            "turn off navigation lights", "Navigation Lights Switch - ON", "bind"
        )
        == "opposite_direction"
    )
    assert (
        check_command_semantics("turn on navigation lights", "Navigation Lights On/Off", "bind")
        == ""
    )
    assert (
        check_command_semantics(
            "turn on navigation lights", "Increase Tail Position Lights Bright/Off/Dim", "selector"
        )
        == ""
    )
    assert (
        check_command_semantics(
            "turn on navigation lights", "Increase WING/TAIL Light Switch, BRT/OFF/DIM", "selector"
        )
        == ""
    )


def test_flight_engineer_core_presets_and_flow() -> None:
    assert normalize_power_mode("") is None
    assert normalize_power_mode("combat power") == "combat"
    assert normalize_power_mode("climb power") == "climb"
    assert normalize_power_mode("max continuous") == "max_continuous"
    assert normalize_power_mode("cruise") == "cruise"
    assert normalize_power_mode("radiators auto") == "radiators_auto"
    assert normalize_power_mode("open radiators") == "radiators_open"
    assert normalize_power_mode("approach power") == "approach"
    assert normalize_power_mode("flight idle") == "idle"
    assert normalize_power_mode("nonsense") is None
    for false_pos in (
        "cut off idle",
        "combat air patrol",
        "final approach",
        "approach speed",
        "cleared for takeoff",
        "next gate",
        "cross the gate",
    ):
        assert normalize_power_mode(false_pos) is None

    from dcsctl.core.tts import sanitize_for_speech  # noqa: PLC0415

    assert "pounds per hour" in sanitize_for_speech("Fuel flow 1200 lbs/hr")

    with pytest.raises(ValueError, match="Unknown power mode"):
        plan_power_mode("P-51D", "warp speed")

    p51_wep = plan_power_mode("P-51D", "combat power")
    assert p51_wep.steps[0].control_query == "Propeller RPM"
    assert p51_wep.steps[-1].control_query == "Throttle Both"
    p51_climb = plan_power_mode("P-51D", "climb power")
    assert p51_climb.steps[0].control_query == "Throttle Both"
    assert plan_power_mode("F-14B", "radiators auto").steps == ()
    assert plan_power_mode("F-14B", "radiators open").steps == ()
    assert plan_power_mode("F-16C_50", "radiators auto").steps == ()
    assert plan_power_mode("A-4E-C", "approach").steps[0].control_query == "APC"
    assert plan_power_mode("Su-33", "approach").steps[0].control_query == "Autothrust"
    assert plan_power_mode("FA-18C_hornet", "approach").steps[0].control_query == (
        "ATC Engage/Disengage"
    )
    assert plan_power_mode("F-14B", "approach").steps[0].control_query == "Auto Throttle"
    assert plan_power_mode("A-10A", "combat power").steps[0].value == -1.0

    no_ctx = FlightContext(sim="nuclear_option", airborne=True, coolant_temp_c=130.0)
    assert decide_engine_assist(no_ctx, 0.0, 20.0).action == "none"

    hot_c = decide_engine_assist(
        FlightContext(aircraft="P-51D", airborne=True, coolant_temp_c=118.0), 0.0, 20.0
    )
    assert hot_c.action == "radiators_open"
    assert "Coolant" in hot_c.callout

    hot_o = decide_engine_assist(
        FlightContext(aircraft="P-51D", airborne=True, oil_temp_c=90.0),
        0.0,
        20.0,
        profile=EngineAssistProfile(auto_radiators=False),
    )
    assert hot_o.action == "advisory"
    assert "Oil" in hot_o.callout

    low_e = decide_engine_assist(
        FlightContext(aircraft="F-16C_50", airborne=True, aoa_deg=20.0, ias_kt=150.0), 0.0, 20.0
    )
    assert low_e.reason == "low_energy"
    bingo_lbs = decide_engine_assist(
        FlightContext(aircraft="F-16C_50", airborne=True, fuel_internal=250.0), 0.0, 20.0
    )
    assert bingo_lbs.reason == "bingo_fuel"
    bingo_frac = decide_engine_assist(
        FlightContext(aircraft="F-16C_50", airborne=True, fuel_internal=0.08), 0.0, 20.0
    )
    assert bingo_frac.reason == "bingo_fuel"
    ext_tank = decide_engine_assist(
        FlightContext(aircraft="F-16C_50", airborne=True, fuel_internal=1.05), 0.0, 20.0
    )
    assert ext_tank.reason == "nominal"
    nom = decide_engine_assist(
        FlightContext(aircraft="F-16C_50", airborne=True, fuel_internal=3000.0), 0.0, 20.0
    )
    assert nom.reason == "nominal"

    # Compiled Slate flight_engineer_flow coverage.
    flow_dec = flight_engineer_flow(
        {
            "aircraft": "P-51D",
            "flight.ias_mps": "100",
            "flight.altitude_agl_m": "500",
            "flight.engine.Temperature.left": "118",
        },
        0.0,
        30.0,
        True,
    )
    assert flow_dec.action == "radiators_open"


def test_flight_engineer_adapter_and_controller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    ev_set = threading.Event()
    ev_set.set()
    with pytest.raises(InterruptedError):
        flight_engineer.execute_power_mode(ChatSettings(cockpit_commands=True), "combat", ev_set)
    with pytest.raises(InvalidInputError):
        flight_engineer.execute_power_mode(ChatSettings(cockpit_commands=False), "combat", stop)

    settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, auto_engine_management=True
    )
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-16C_50", "session": "s1"})
    no_rad = flight_engineer.execute_power_mode(settings, "radiators auto", stop).lower()
    assert "no manual radiator" in no_rad

    thr = Tool(
        "axis",
        "axis_a2004cdnil",
        "axis",
        "Throttle Both",
        "Axis",
        '{"type":"number","minimum":-1,"maximum":1}',
    )
    prop = Tool(
        "bios",
        "PROPELLER_RPM",
        "set_state",
        "Propeller RPM",
        "Engine",
        '{"type":"integer","minimum":0,"maximum":65535}',
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: ())
    assert "No matching writable" in flight_engineer.execute_power_mode(settings, "combat", stop)

    fuzzy_thr = Tool("axis", "axis_f", "axis", "Engine Throttle", "Axis", '{"type":"number"}')
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (fuzzy_thr,))
    monkeypatch.setattr(dcs_tools, "execute", MagicMock(side_effect=ValueError("fail")))
    assert "No matching writable" in flight_engineer.execute_power_mode(settings, "combat", stop)

    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (thr,))
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_k: "ok")
    assert "Applied: Throttle Both" in flight_engineer.execute_power_mode(settings, "combat", stop)

    def cancel_on_exec(*_a: Any, **_k: Any) -> str:
        stop.set()
        return "ok"

    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "P-51D", "session": "s1"})
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (prop, thr))
    monkeypatch.setattr(dcs_tools, "execute", cancel_on_exec)
    with pytest.raises(InterruptedError):
        flight_engineer.execute_power_mode(settings, "combat", stop)
    stop.clear()


def test_flight_engineer_controller_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, auto_engine_management=True
    )
    ctrl = flight_engineer.FlightEngineerController()
    assert ctrl.step(ChatSettings(cockpit_commands=False), stop) is None
    monkeypatch.setattr(auto_cms, "read_dcs_state", lambda *_a, **_k: None)
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda *_a: None)
    assert ctrl.step(settings, stop, now=20.0) is None

    bms_ctx = FlightContext(
        sim="bms", aircraft="F-16C_50", session="b1", airborne=True, fuel_internal=200.0
    )
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda *_a: (MagicMock(), bms_ctx, MagicMock()),
    )
    bms_settings = settings.model_copy(update={"enabled_sims": ("bms",)})
    bms_dec = ctrl.step(bms_settings, stop, now=20.0)
    assert bms_dec is not None
    assert bms_dec.reason == "bingo_fuel"
    assert ctrl.step(bms_settings, stop, now=21.0) is None
    ctrl.reset()

    hot_ctx = FlightContext(
        sim="dcs", aircraft="P-51D", session="s1", airborne=True, coolant_temp_c=119.0
    )
    monkeypatch.setattr(auto_cms, "read_dcs_state", lambda *_a, **_k: (hot_ctx, MagicMock()))
    monkeypatch.setattr(
        flight_engineer, "execute_power_mode", MagicMock(side_effect=DcsctlError("err"))
    )
    adv_err = ctrl.step(settings, stop, now=50.0)
    assert adv_err is not None
    assert adv_err.action == "advisory"
    assert "open radiators manually" in adv_err.callout
    ctrl.reset()
    monkeypatch.setattr(
        flight_engineer, "execute_power_mode", MagicMock(side_effect=InterruptedError("cancelled"))
    )
    assert ctrl.step(settings, stop, now=50.0) is None
    monkeypatch.setattr(
        flight_engineer,
        "execute_power_mode",
        lambda *_a: "Radiators open. Applied: Radiator Control.",
    )
    dcs_dec = ctrl.step(settings, stop, now=50.0)
    assert dcs_dec is not None
    assert dcs_dec.action == "radiators_open"
    ctrl.reset()
    monkeypatch.setattr(
        flight_engineer,
        "execute_power_mode",
        lambda *_a: "Radiators open. (No matching writable controls in live catalogue.)",
    )
    adv_dec = ctrl.step(settings, stop, now=50.0)
    assert adv_dec is not None
    assert adv_dec.action == "advisory"
    assert "Coolant hot" in adv_dec.callout
    assert "open radiators manually" in adv_dec.callout
    ctrl.reset()
    oil_ctx = FlightContext(
        sim="dcs", aircraft="P-51D", session="s1", airborne=True, oil_temp_c=95.0
    )
    monkeypatch.setattr(auto_cms, "read_dcs_state", lambda *_a, **_k: (oil_ctx, MagicMock()))
    oil_dec = ctrl.step(settings, stop, now=80.0)
    assert oil_dec is not None
    assert oil_dec.action == "advisory"
    assert "Oil hot" in oil_dec.callout
    assert "Coolant" not in oil_dec.callout
    assert "open radiators manually" in oil_dec.callout


def test_flight_engineer_slash_assistant_and_mcp_wiring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, auto_engine_management=True
    )
    monkeypatch.setattr(flight_engineer, "execute_power_mode", lambda *_a: "radiators open")

    store = ChatStore(tmp_path / "chat")
    store.save_settings(settings)
    cid = store.new_chat()
    assert "enabled" in (slash_commands.reply(store, cid, "/assist engine on", stop) or "")
    assert "disabled" in (slash_commands.reply(store, cid, "/assist engine off", stop) or "")
    assert "Usage: /power" in (slash_commands.reply(store, cid, "/power", stop) or "")
    assert slash_commands.reply(store, cid, "/power combat", stop) == "radiators open"
    store.save_settings(settings.model_copy(update={"dcs_dir": ""}))
    assert slash_commands.reply(store, cid, "/power combat", stop) == "radiators open"
    store.save_settings(settings)

    # Compound ops toggles preserve earlier settings updates instead of clobbering.
    s0 = store.settings()
    sim_assistant._ops_tool(store, s0, "set_auto_cms", {"enabled": True}, stop)
    eng_res = sim_assistant._ops_tool(store, s0, "set_engine_assist", {"enabled": True}, stop)
    assert eng_res == ("Flight Engineer assist enabled.", {})
    assert store.settings().auto_countermeasures is True
    assert store.settings().auto_engine_management is True

    pwr_res = sim_assistant._ops_tool(
        store, store.settings(), "set_power_mode", {"mode": "combat"}, stop
    )
    assert pwr_res == ("radiators open", {})
    with pytest.raises(ValueError, match="requires a mode string"):
        sim_assistant._ops_tool(store, store.settings(), "set_power_mode", {"mode": ""}, stop)
    with pytest.raises(ValueError, match="question"):
        sim_assistant._ops_tool(
            store,
            store.settings(),
            "set_power_mode",
            {"mode": "combat"},
            stop,
            "c1",
            "how do I get more power?",
        )

    # Slash _finish enforces repeat-call guard when confirm_destructive=True (1x refused, 3x runs).
    eject_tool = Tool("native", "d83", "bind", "Eject (3 times)", "Emergency")
    refused = slash_commands._finish(
        store,
        ("k", cid),
        slash_commands.Prompt("F-16C_50", "s1", (), 9e9),
        eject_tool,
        None,
        stop,
        "eject",
    )
    assert "Repeat call required" in refused
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_kw: "Eject: sent.")
    assert (
        slash_commands._finish(
            store,
            ("k", cid),
            slash_commands.Prompt("F-16C_50", "s1", (), 9e9),
            eject_tool,
            None,
            stop,
            "eject eject eject",
        )
        == "Eject: sent."
    )

    server = mcp_server.create_server(store)
    tools_map = {t.name: t.fn for t in server._tool_manager.list_tools()}
    assert "enabled" in tools_map["set_engine_assist"](enabled=True)
    assert "disabled" in tools_map["set_engine_assist"](enabled=False)
    assert tools_map["set_power_mode"](mode="combat") == "radiators open"


def test_flight_engineer_ui_poll_and_paused_multisim_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, auto_engine_management=True
    )
    store = ChatStore(tmp_path / "chat")
    store.save_settings(settings)

    win = MagicMock(spec=chat_ui.ChatWindow)
    win.store = store
    win.stop = stop
    win.status = MagicMock()
    win.mailbox = MagicMock()
    win.eng_job = Future()
    win.assist_pool = MagicMock()
    win.flight_engineer = flight_engineer.FlightEngineerController()
    chat_ui.ChatWindow._poll_flight_engineer(win)
    done_fut: Future[EngineAssistDecision | None] = Future()
    done_fut.set_result(
        EngineAssistDecision(action="advisory", callout="Bingo fuel!", reason="bingo_fuel")
    )
    win.eng_job = done_fut
    updated = settings.model_copy(
        update={"voice_tts_enabled": True, "auto_engine_management": True}
    )
    store.save_settings(updated)
    chat_ui.ChatWindow._poll_flight_engineer(win)
    win._speak.assert_called_once_with("Bingo fuel!", priority="urgent")
    win.assist_pool.submit.assert_called_once()
    quiet_fut: Future[EngineAssistDecision | None] = Future()
    quiet_fut.set_result(
        EngineAssistDecision(action="advisory", callout="Check oil!", reason="oil_overheat")
    )
    win.eng_job = quiet_fut
    store.save_settings(settings.model_copy(update={"voice_tts_enabled": False}))
    chat_ui.ChatWindow._poll_flight_engineer(win)
    assert win._speak.call_count == 1
    empty_fut: Future[EngineAssistDecision | None] = Future()
    empty_fut.set_result(None)
    win.eng_job = empty_fut
    chat_ui.ChatWindow._poll_flight_engineer(win)
    assert win._speak.call_count == 1
    silent_fut: Future[EngineAssistDecision | None] = Future()
    silent_fut.set_result(EngineAssistDecision(action="advisory", callout="", reason="nominal"))
    win.eng_job = silent_fut
    chat_ui.ChatWindow._poll_flight_engineer(win)
    assert win._speak.call_count == 1


def test_paused_multisim_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    paused_ctx = FlightContext(sim="bms", aircraft="F-16C_50", session="bms-1", paused=True)
    fake_plug = MagicMock()
    fake_plug.display_name = "Falcon BMS"
    fake_plug.sim_id = "bms"
    fake_plug.read_state.return_value = (paused_ctx, MagicMock())
    monkeypatch.setattr(sim_registry, "load_plugin", lambda _sid: fake_plug)
    with pytest.raises(InvalidInputError, match="paused"):
        sim_registry.execute_sim_control("sim:bms:SimGear", ("bms",))

    bms_plug = BmsSimPlugin(reader=lambda _n, _s: None)
    monkeypatch.setattr(bms_plug, "read_state", lambda: (paused_ctx, MagicMock()))
    with pytest.raises(InvalidInputError, match="paused"):
        bms_plug._guard_not_multiplayer()

    no_plug = NuclearOptionPlugin()
    no_paused = FlightContext(sim="nuclear_option", aircraft="FS-12", session="n1", paused=True)
    monkeypatch.setattr(no_plug, "read_state", lambda: (no_paused, MagicMock()))
    with pytest.raises(InvalidInputError, match="paused"):
        no_plug._guard_not_multiplayer()


def test_chucks_workflows_and_300_cell_multisim_grid() -> None:
    all_wf = list_workflow_specs()
    assert len(all_wf) == 74
    f15_land = find_workflow_spec("landing", "F-15C")
    assert f15_land is not None
    assert f15_land.tool_protocol == PROTOCOL_NOTE

    assert "radar_lock" not in {w.workflow_id for w in list_workflow_specs("A-10A")}
    assert "radar_lock" not in {w.workflow_id for w in list_workflow_specs("a-10a")}
    assert "radar_lock" not in {w.workflow_id for w in list_workflow_specs("P-51D")}
    assert "weapons_attack" not in {w.workflow_id for w in list_workflow_specs("tf-51d")}
    assert "carrier_launch" not in {w.workflow_id for w in list_workflow_specs("F-15C")}
    assert "carrier_launch" in {w.workflow_id for w in list_workflow_specs("Su-33")}
    assert "radar_lock" in {w.workflow_id for w in list_workflow_specs("F-22A")}
    assert "air_to_ground" not in {w.workflow_id for w in list_workflow_specs("F-15C")}
    assert "air_to_ground" in {w.workflow_id for w in list_workflow_specs("F-16C_50")}
    assert find_workflow_spec("merlin power rpm", "P-51D") is not None
    assert find_workflow_spec("air to air refueling", "F-16C_50") is not None

    grid = build_coverage_grid()
    summary = summarize_coverage_grid(grid)
    assert summary == grid_matrix_flow()
    assert summary["total"] == 300
    assert summary["applicable"] == 246
    assert summary["pruned"] == 54
    assert summary["canonical_live"] == 196
    assert summary["by_sim"] == {"dcs": 228, "bms": 11, "nuclear_option": 7}

    for cell in grid:
        if cell.applicable:
            assert cell.situation
            assert len(cell.voice_prompts) >= 2
            assert cell.prune_reason == ""
        else:
            assert cell.prune_reason
            assert cell.canonical_live is False


def test_llm_usage_and_spend_tracking(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    cid = store.new_chat()
    assert trace_store.usage_summary(store)["total_calls"] == 0

    trace_store.record_llm_usage(
        store, "lfm", "lfm", {"prompt_tokens": 500, "completion_tokens": 50}
    )
    trace_store.record_llm_usage(
        store,
        "openrouter",
        "openai/gpt-4.1-mini",
        {"prompt_tokens": 2000, "completion_tokens": 100},
    )
    trace_store.record_llm_usage(
        store,
        "openrouter",
        "openai/gpt-4.1-mini",
        {"prompt_tokens": 1000, "completion_tokens": 50, "cost": 0.0025},
    )
    trace_store.record_llm_usage(
        store,
        "openrouter",
        "openrouter/free",
        {"prompt_tokens": "bad", "completion_tokens": True, "cost": float("inf")},
    )
    summary = trace_store.usage_summary(store)
    assert summary["total_calls"] == 4
    assert summary["lfm_calls"] == 1
    assert summary["cloud_calls"] == 3
    assert summary["prompt_tokens"] == 3500
    assert summary["completion_tokens"] == 200
    assert summary["cost_usd"] > 0.0025
    assert "LLM spend:" in summary["summary"]

    debrief = trace_store.debrief_report(store, cid)
    assert "LLM spend:" in debrief


def test_carrier_launch_ranking_guards_and_deck_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace  # noqa: PLC0415

    from dcsctl.adapters import catalog_tools, dcs_tools  # noqa: PLC0415
    from dcsctl.core.assists import (  # noqa: PLC0415
        format_flight_context,
        parse_dcs_flight_state,
    )
    from dcsctl.core.control_index import ControlEntry  # noqa: PLC0415
    from dcsctl.core.flight_engineer import PowerStep  # noqa: PLC0415
    from dcsctl.core.mission_corpus import (  # noqa: PLC0415
        build_mission_prompts,
        build_tiered_probes,
    )
    from dcsctl.core.scenario_builder import ScenarioSpec  # noqa: PLC0415

    # Camera/view mismatch guard + ControlEntry view demotion
    assert (
        is_mechanical_lock_mismatch("salute the shooter", "Aircraft carrier catapult crew camera")
        == "camera_view_mismatch"
    )
    assert (
        is_mechanical_lock_mismatch("catapult camera", "Aircraft carrier catapult crew camera")
        == ""
    )
    # Real gun/trigger/sight switches containing "camera" must NEVER be blocked or demoted
    assert (
        is_mechanical_lock_mismatch("fire guns", "CAMERA/GUN Trigger - SECOND DETENT", "F-16C_50")
        == ""
    )
    assert (
        is_mechanical_lock_mismatch("arm guns", "Gun safety switch GUN CAMERA SIGHT", "P-51D") == ""
    )
    gun_trig = ControlEntry(
        control_id="gt",
        aircraft="F-16C_50",
        source="native",
        identifier="trig",
        interface="bind",
        label="CAMERA/GUN Trigger - SECOND DETENT",
        category="HOTAS",
    )
    assert gun_trig.score({"gun", "trigger"}, {"gun", "trigger"}) >= 8.0
    hook_entry = ControlEntry(
        control_id="h",
        aircraft="FA-18C_hornet",
        source="native",
        identifier="d120",
        interface="bind",
        label="Catapult Hook-Up",
        category="General",
        bindings=("U",),
    )
    cam_entry = ControlEntry(
        control_id="c",
        aircraft="FA-18C_hornet",
        source="native",
        identifier="f9",
        interface="bind",
        label="Aircraft carrier catapult camera",
        category="View",
        bindings=("RCtrl+F9",),
    )
    assert hook_entry.score({"catapult"}, {"catapult", "cat"}) > cam_entry.score(
        {"catapult"}, {"catapult", "cat"}
    )
    assert cam_entry.score({"catapult", "camera"}, {"catapult", "camera"}) > cam_entry.score(
        {"catapult"}, {"catapult"}
    )

    # rank_commands demotes circuit breakers, emergency controls, two-way else binds, fixed_step
    tools = [
        SimpleNamespace(
            label="Increase CB LAUNCH BAR, ON/OFF",
            category="Circuit Breakers",
            interface="fixed_step",
        ),
        SimpleNamespace(label="Emergency Flaps Down", category="Flight Control", interface="bind"),
        SimpleNamespace(
            label="Flap Handle - DOWN else STOP", category="Flight Control", interface="bind"
        ),
        SimpleNamespace(label="Flap Handle - DOWN", category="Flight Control", interface="bind"),
        SimpleNamespace(label="Catapult Hook-Up", category="General", interface="bind"),
    ]
    assert dcs_tools.rank_commands(tools, "hook up to the catapult")[0].label == "Catapult Hook-Up"
    assert dcs_tools.rank_commands(tools, "flaps down")[0].label == "Flap Handle - DOWN"

    # flight_engineer._match_step_tool interface matching & fallback branches
    fake_tools = (
        catalog_tools.Tool("native", "d66", "bind", "Throttle Step (Both) - Increase", "Systems"),
        catalog_tools.Tool("axis", "axis_a2004cdnil", "axis", "Throttle Both", "Axis"),
        catalog_tools.Tool("bios", "COOLANT", "set_state", "Coolant Control Switch", "Engine"),
    )
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _a: fake_tools)
    m_axis = flight_engineer._match_step_tool(
        tmp_path, "FA-18C_hornet", PowerStep(control_query="Throttle Both", value=-1.0)
    )
    assert m_axis is not None
    assert m_axis[1] == "Throttle Both"
    m_int = flight_engineer._match_step_tool(
        tmp_path, "P-51D", PowerStep(control_query="Coolant Control", value=2)
    )
    assert m_int is not None
    assert m_int[1] == "Coolant Control Switch"
    # Fallback when no matching typed interface exists
    no_typed = (catalog_tools.Tool("native", "d1", "bind", "Coolant Control Toggle", "Engine"),)
    monkeypatch.setattr(dcs_tools, "commands", lambda _p, _a: no_typed)
    assert (
        flight_engineer._match_step_tool(
            tmp_path, "P-51D", PowerStep(control_query="Coolant Control", value=-1.0)
        )
        is not None
    )
    assert (
        flight_engineer._match_step_tool(
            tmp_path, "P-51D", PowerStep(control_query="Coolant Control", value=2)
        )
        is not None
    )
    assert (
        flight_engineer._match_step_tool(
            tmp_path, "P-51D", PowerStep(control_query="Coolant Control", value=None)
        )
        is not None
    )

    # Carrier-relative deck summary parsing & prompt formatting (full + minimal)
    full_ctx = parse_dcs_flight_state(
        {
            "aircraft": "FA-18C_hornet",
            "flight.carrier.name": "CVN-74 Stennis",
            "flight.carrier.distance_m": "64.0",
            "flight.carrier.rel_fwd_m": "61.4",
            "flight.carrier.rel_right_m": "17.9",
            "flight.carrier.heading_deg": "0.0",
            "flight.carrier.speed_mps": "12.85",
        }
    )
    assert "CVN-74 Stennis" in full_ctx.carrier_deck
    assert "fwd +61m/right +18m" in full_ctx.carrier_deck
    assert "25 kt" in full_ctx.carrier_deck
    assert "Carrier: CVN-74 Stennis" in format_flight_context(full_ctx)
    min_ctx = parse_dcs_flight_state({"flight.carrier.name": "Stennis"})
    assert min_ctx.carrier_deck == "Stennis"

    # Carrier deck prompts & probes for both catapult and ski-jump (Su-33)
    assert "unfold wings" in build_mission_prompts(
        ScenarioSpec(aircraft="Su-33", situation="carrier_deck", use_carrier=True)
    )
    assert "salute the shooter" in build_mission_prompts(
        ScenarioSpec(aircraft="FA-18C_hornet", situation="carrier_deck", use_carrier=True)
    )
    assert (
        build_tiered_probes(
            ScenarioSpec(aircraft="Su-33", situation="carrier_deck", use_carrier=True)
        )[1].expected_intent
        == "wing_unfold"
    )
    assert (
        build_tiered_probes(
            ScenarioSpec(aircraft="FA-18C_hornet", situation="carrier_deck", use_carrier=True)
        )[2].expected_intent
        == "catapult_salute"
    )


def test_build_script_node_dir_cross_platform_and_resolved_game_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    build_py = Path(__file__).resolve().parents[1] / "scripts" / "build.py"
    spec = importlib.util.spec_from_file_location("joker_build_script_test", build_py)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["joker_build_script_test"] = mod
    spec.loader.exec_module(mod)

    fake_bin = tmp_path / "custom_node"
    fake_bin.mkdir()
    (fake_bin / "node").write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(mod.sys, "platform", "linux")
    monkeypatch.setattr(mod.shutil, "which", lambda _t: None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NODE_DIR", "custom_node")
    found, env = mod._find_node_tool("node")
    assert Path(found).is_absolute()
    assert Path(found) == (fake_bin / "node").resolve()
    assert str(fake_bin.resolve()) in env["PATH"]
    monkeypatch.setattr(mod.shutil, "which", lambda _t: "custom_node/node")
    found_rel, _ = mod._find_node_tool("node")
    assert Path(found_rel).is_absolute()
    assert Path(found_rel) == (fake_bin / "node").resolve()
    monkeypatch.setattr(mod.shutil, "which", lambda _t: None)

    rel_game = tmp_path / "no_game"
    (rel_game / "BepInEx" / "core").mkdir(parents=True)
    (rel_game / "BepInEx" / "core" / "BepInEx.dll").write_bytes(b"")
    (rel_game / "NuclearOption_Data" / "Managed").mkdir(parents=True)
    (rel_game / "NuclearOption_Data" / "Managed" / "UnityEngine.dll").write_bytes(b"")
    (rel_game / "NuclearOption_Data" / "Managed" / "UnityEngine.CoreModule.dll").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mod.shutil, "which", lambda t: "/usr/bin/dotnet" if t == "dotnet" else None)
    captured: list[list[str]] = []
    monkeypatch.setattr(mod, "_run", lambda cmd, **_k: captured.append(list(cmd)))
    mod.cmd_plugin(mod.BuildOptions(game_dir=Path("no_game")))
    assert captured
    assert any(f"-p:GameDir={rel_game.resolve()}" in cmd for cmd in captured)


def test_greptile_flight_engineer_bms_warbird_and_dotenv_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.core.control_index import ControlEntry  # noqa: PLC0415
    from dcsctl.core.env_config import parse_dotenv  # noqa: PLC0415
    from dcsctl.core.mission_corpus import PilotProbe, evaluate_debug_delta  # noqa: PLC0415

    # #48 + pass-2 #05: Quoted .env values strip trailing comments AND preserve inner apostrophes.
    parsed = parse_dotenv(
        'DCS_INSTALL_DIR="C:\\Program Files\\DCS" # standalone\n'
        "USER_DIR='C:\\Games\\Pilot's DCS'\n"
        "APOS_NOTE='Pilot's' # 'quoted'\n"
        'HASH_IN="x # y"\n'
        'UNCLOSED="raw\n'
    )
    assert parsed == {
        "DCS_INSTALL_DIR": r"C:\Program Files\DCS",
        "USER_DIR": r"C:\Games\Pilot's DCS",
        "APOS_NOTE": "Pilot's",
        "HASH_IN": "x # y",
        "UNCLOSED": '"raw',
    }

    # #50: auto_radiators=False emits manual advisory wording (never "opening radiators").
    man_c = decide_engine_assist(
        FlightContext(aircraft="P-51D", airborne=True, coolant_temp_c=118.0),
        0.0,
        20.0,
        profile=EngineAssistProfile(auto_radiators=False),
    )
    assert man_c.action == "advisory"
    assert "open radiators manually" in man_c.callout
    assert "opening radiators" not in man_c.callout

    # #51: BMS low fuel at 3.0 lb and 0.0 lb triggers bingo_fuel.
    for low_lb in (3.0, 0.0):
        bms_low = decide_engine_assist(
            FlightContext(sim="bms", aircraft="F-16C_50", airborne=True, fuel_internal=low_lb),
            0.0,
            20.0,
        )
        assert bms_low.reason == "bingo_fuel"

    # #35/#36: Disabled DCS skips DCS; BMS uses AFABFull/AFIdle/ATC or manual approach.
    stop = threading.Event()
    bms_only = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, enabled_sims=("bms",))
    monkeypatch.setattr(dcs_tools, "identity", MagicMock(side_effect=AssertionError("DCS called!")))
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda _s: None)
    with pytest.raises(InvalidInputError, match="No enabled DCS or Falcon BMS"):
        flight_engineer.execute_power_mode(bms_only, "combat power", stop)

    def _entry(cb: str) -> ControlEntry:
        return ControlEntry(
            control_id=f"bms:{cb}",
            aircraft="Falcon BMS",
            source="bms",
            identifier=cb,
            interface="keybind",
            label=cb,
            category="Flight",
            bindings=("Ctrl+X",),
        )

    fake_bms = MagicMock(display_name="Falcon BMS")
    fake_bms.list_controls.return_value = [_entry("AFABFull"), _entry("AFIdle")]
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _s: (
            fake_bms,
            FlightContext(sim="bms", aircraft="F-16C_50", session="bms-1", airborne=True),
            MagicMock(),
        ),
    )
    sent_bms: list[str] = []

    def _rec_bms(cid: str, *_a: Any, **_k: Any) -> str:
        sent_bms.append(cid)
        return f"ok:{cid}"

    monkeypatch.setattr(sim_registry, "execute_sim_control", _rec_bms)
    assert "MAX AB" in flight_engineer.execute_power_mode(bms_only, "combat power", stop)
    assert "flight idle" in flight_engineer.execute_power_mode(bms_only, "idle", stop)
    assert "no bound approach" in flight_engineer.execute_power_mode(bms_only, "approach", stop)
    assert sent_bms == ["sim:bms:AFABFull", "sim:bms:AFIdle"]

    fake_bms.list_controls.return_value = [_entry("SimF18ThrottleATC")]
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _s: (
            fake_bms,
            FlightContext(sim="bms", aircraft="FA-18C", session="bms-2", airborne=True),
            MagicMock(),
        ),
    )
    assert "Applied:" in flight_engineer.execute_power_mode(bms_only, "approach", stop)
    assert sent_bms[-1] == "sim:bms:SimF18ThrottleATC"

    # #37: Warbird ordered multi-step preset stops if step 1 is missing or step 2 fails.
    dcs_on = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, enabled_sims=("dcs",))
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "P-51D", "session": "s1"})
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: ())
    inc_miss = flight_engineer.execute_power_mode(dcs_on, "combat power", stop)
    assert "Incomplete: stopped at 'Propeller RPM'" in inc_miss
    rpm_t = Tool("bios", "rpm", "set_state", "Propeller RPM", "Engine")
    mix_t = Tool("bios", "mix", "set_state", "Mixture Control", "Engine")
    thr_t = Tool("native", "thr", "axis", "Throttle Both", "Engine")
    monkeypatch.setattr(dcs_tools, "commands", lambda *_a: (rpm_t, mix_t, thr_t))
    monkeypatch.setattr(
        dcs_tools,
        "execute",
        lambda _s, cid, *_a, **_k: (
            "ok"
            if cid == dcs_tools.command_id(rpm_t)
            else (_ for _ in ()).throw(DcsctlError("fail"))
        ),
    )
    inc_err = flight_engineer.execute_power_mode(dcs_on, "combat power", stop)
    assert "Incomplete: stopped at 'Mixture Control'" in inc_err
    assert "Applied before stopping: Propeller RPM." in inc_err

    # #46: evaluate_debug_delta rejects unrelated seq/tactical bump and prose mentioning "switch".
    probe = PilotProbe(
        tier="simple", spoken_text="Hey Joker, gear down", expected_intent="gear_down"
    )
    delta = evaluate_debug_delta(
        probe,
        "Hey Joker, gear down",
        "gear down",
        "The gear switch is on the left panel.",
        {"request_seq": "1", "last": "ok"},
        {"request_seq": "2", "last": "tactical"},
    )
    assert delta.matched_expectation is False
    assert delta.delta_reason == "no_dcs_effect"


def test_pr74_greptile_followup_build_script_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover scripts/build.py _docker_daemon_ready, _dotnet_test_tfm, and cmd_all skip."""
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("joker_build_cov_test", repo / "scripts/build.py")
    assert spec is not None
    assert spec.loader is not None
    build_mod: Any = importlib.util.module_from_spec(spec)
    sys.modules["joker_build_cov_test"] = build_mod
    spec.loader.exec_module(build_mod)

    monkeypatch.setattr(build_mod.shutil, "which", lambda _x: None)
    assert build_mod._docker_daemon_ready() is False
    monkeypatch.setattr(build_mod.shutil, "which", lambda _x: "docker")
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0)
    )
    assert build_mod._docker_daemon_ready() is True
    monkeypatch.setattr(
        build_mod.subprocess,
        "run",
        lambda *_a, **_k: (_ for _ in ()).throw(subprocess.TimeoutExpired("docker", 5)),
    )
    assert build_mod._docker_daemon_ready() is False
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout="10.0.301\n")
    )
    assert build_mod._dotnet_test_tfm("dotnet") == "net10.0"
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout="dev\n")
    )
    assert build_mod._dotnet_test_tfm("dotnet") == "net8.0"
    monkeypatch.setattr(
        build_mod.subprocess, "run", lambda *_a, **_k: (_ for _ in ()).throw(OSError("missing"))
    )
    assert build_mod._dotnet_test_tfm("dotnet") == "net8.0"
    ran_steps: list[str] = []

    def _rec(name: str) -> Any:
        def _fn(_o: object) -> None:
            ran_steps.append(name)

        return _fn

    monkeypatch.setattr(build_mod, "cmd_check", _rec("check"))
    monkeypatch.setattr(build_mod, "cmd_lua_lint", _rec("lua"))
    monkeypatch.setattr(build_mod, "cmd_wheel", _rec("wheel"))
    monkeypatch.setattr(build_mod, "cmd_mutations", _rec("mut"))
    monkeypatch.setattr(build_mod, "cmd_plugin", _rec("plugin"))
    monkeypatch.setattr(build_mod.shutil, "which", lambda _x: None)
    monkeypatch.setattr(build_mod, "_docker_daemon_ready", lambda: False)
    build_mod.cmd_all(build_mod.BuildOptions())
    assert ran_steps == ["check", "wheel", "mut", "plugin"]


def test_pr74_greptile_followup_bench_check_and_lfm_script() -> None:
    """Cover benchmark_lfm_vs_cloud, check_assistant_commands, and start_lfm.ps1 guards."""
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    repo = Path(__file__).resolve().parents[1]

    def _load(name: str, rel: str) -> Any:
        spec = importlib.util.spec_from_file_location(name, repo / rel)
        assert spec is not None
        assert spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    bench = _load("joker_bench_cov_test", "scripts/benchmark_lfm_vs_cloud.py")
    cms_case = {"id": "compound_cms_msl", "expect": "Auto countermeasures"}
    assert not bench._check_outcome(
        cms_case,
        "Auto countermeasures enabled, but I couldn't read your missiles.",
        [],
        auto_cms_on=True,
    )
    assert not bench._check_outcome(
        cms_case, "Auto countermeasures enabled. No missiles remaining.", [], auto_cms_on=True
    )
    assert bench._check_outcome(
        cms_case, "Auto countermeasures enabled. 2xAIM-9X ready.", [], auto_cms_on=True
    )

    chk = _load("joker_chk_cov_test", "scripts/check_assistant_commands.py")
    assert not chk.verdict(
        "none",
        r"fuel|lb|kg|%|internal|tank",
        [("reply", "Repeat call required: say 'fuel' twice.")],
    )
    assert not chk.verdict(
        "none",
        r"fuel|lb|kg|%|internal|tank",
        [("reply", "Command not confirmed.")],
    )
    assert chk.verdict("none", r"fuel|lb|kg|%|internal|tank", [("reply", "Internal fuel 3200 lb.")])

    ps1 = (repo / "scripts" / "start_lfm.ps1").read_text(encoding="utf-8")
    assert "LFM2.5-1.2B-Instruct-Q4_K_M.gguf" in ps1
    assert "mmproj*" in ps1
    assert "*lfm*" in ps1
