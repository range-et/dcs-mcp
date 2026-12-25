# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for F-16C, FC2024, community mods, Slate Flows, and live stress-test fixes."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl import (
    action_grounding_flow,
    command_safety_flow,
    tactical_divert_flow,
    workflow_family_flow,
)
from dcsctl.adapters import (
    bios,
    bios_mirror,
    catalog_actions,
    dcs_runtime,
    dcs_tools,
    highlight,
    sim_assistant,
    slash_commands,
)
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core import semantic_guard
from dcsctl.core.aircraft_modules import (
    A4E,
    F16,
    F22,
    FC3,
    module_for,
    split_aircraft_query,
)
from dcsctl.core.bios_catalog import BiosControl, BiosInput, BiosOutput
from dcsctl.core.clickable import parse_clickabledata
from dcsctl.core.dcsbios import FRAME_SYNC, ExportMemory
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.semantic_guard import (
    check_action_grounding,
    check_command_semantics,
    check_live_state_grounding,
    is_destructive_request,
)
from dcsctl.core.tactical import TacticalAirbase, normalize_fuel_kg
from dcsctl.core.voice import parse_joy_ptt
from dcsctl.core.workflows import family_for_aircraft, find_workflow_spec, list_workflow_specs


def test_compiled_slate_flows_and_safety_guards() -> None:
    assert command_safety_flow("pull fuel shutoff", "External Tank", "set_state") == (
        "destructive_command_blocked"
    )
    assert command_safety_flow("gear up", "LG Handle - UP", "bind") == ""
    assert tactical_divert_flow((), 0.0, 0.0, 0.0, 1.69, "F-16C_50") is None
    base = (TacticalAirbase(name="Vaziani", coalition=2, x=1852.0, y=0.0, z=0.0),)
    divert = tactical_divert_flow(base, 0.0, 0.0, 0.0, 1.69, "F-16C_50")
    assert divert is not None
    assert divert["airbase"] == "Vaziani"
    assert divert.get("has_enough_fuel") is None
    f15_low = tactical_divert_flow(base, 0.0, 0.0, 0.0, 3.5, "F-15C")
    assert f15_low is not None
    assert f15_low.get("has_enough_fuel") is False

    assert is_destructive_request("eject") == "destructive_command_blocked"
    assert is_destructive_request("fuel shut-off") == "destructive_command_blocked"
    assert (
        is_destructive_request("shut off the engine", "Throttle") == "destructive_command_blocked"
    )
    assert (
        is_destructive_request("cut off the fuel", "ENGINE FEED Knob")
        == "destructive_command_blocked"
    )
    assert is_destructive_request("shut off fuel flow", "ENGINE FEED Knob") == (
        "destructive_command_blocked"
    )
    assert is_destructive_request("turn fuel shut-off valve on", "Fuel Shut-Off Valve") == ""
    assert is_destructive_request("open fuel valve", "Fuel Shut-Off Valve") == ""
    assert is_destructive_request("shut off the landing lights", "Landing Lights") == ""
    assert is_destructive_request("master arm on") == ""
    assert check_command_semantics("eject", "Ejection", "bind") == "destructive_command_blocked"
    assert check_action_grounding("arm", "Master arm engaged.", True) == ""
    assert check_action_grounding("arm", "   ", False) == ""
    assert check_action_grounding("arm", "Unable to arm.", False) == ""
    assert check_action_grounding("arm", "Master arm engaged.", False).startswith(
        "No cockpit command"
    )
    assert check_action_grounding(
        "Could you lower the gear?", "The gear is now in the down position.", False
    ).startswith("No cockpit command")
    assert (
        check_action_grounding(
            "How should the selector be set?", "The selector should be set to AUTO.", False
        )
        == ""
    )
    assert check_action_grounding("hi", "Standing by.", False) == ""
    assert check_live_state_grounding("is master arm on?", "Master arm is ON.", False) != ""
    assert (
        check_live_state_grounding("How much fuel is available?", "You have 4000 lbs.", False) != ""
    )
    assert check_live_state_grounding("Check my battery", "Battery is ON.", False) != ""
    assert check_live_state_grounding("Is the battery switch modeled?", "Yes.", False) == ""
    assert normalize_fuel_kg(None) is None
    assert normalize_fuel_kg(True) is None
    assert normalize_fuel_kg(float("nan")) is None
    assert normalize_fuel_kg(-1.0) is None
    assert normalize_fuel_kg(1.69) is None
    assert normalize_fuel_kg(1.69, "F-16C_50") is None
    assert normalize_fuel_kg(0.0, "F-15C") == 0.0
    assert normalize_fuel_kg(3.5, "F-15C") == 3.5
    assert normalize_fuel_kg(3478.0) == 3478.0
    assert parse_joy_ptt("Joy0:Btn0") is None
    assert parse_joy_ptt("Joy00:Btn01") is None
    assert parse_joy_ptt("Joy0:Btn1") == (0, 1)


def test_f16c_fc2024_and_mod_registration_and_clickable_parsing(tmp_path: Path) -> None:
    assert "F-16C_50" in F16
    assert {"F-5E-3_FC", "F-86F_FC", "MiG-15bis_FC"} <= FC3
    assert "A-4E-C" in A4E
    assert "F-22A" in F22
    assert module_for("F-16C_50") is not None
    assert family_for_aircraft("viper") == "F-16C_50"
    assert family_for_aircraft("F-5E-3_FC") == "F-15C"
    assert len(list_workflow_specs("f16")) == 4
    assert dcs_tools.normalize_aircraft("f-5e_fc") == "F-5E-3_FC"
    assert dcs_tools.normalize_aircraft("A-4") == "A-4E-C"
    assert dcs_tools.normalize_aircraft("F22") == "F-22A"
    assert dcs_tools.normalize_aircraft("raptor") == "F-22A"

    # Single-engine FC2024 cold start & unambiguous gear checks
    f86_cs = find_workflow_spec("cold_start", "F-86F_FC")
    assert f86_cs is not None
    assert all("RPM.right" not in c for s in f86_cs.steps for c in s.telemetry_checks)
    f16_to = find_workflow_spec("takeoff", "F-16C_50")
    f16_ld = find_workflow_spec("landing", "F-16C_50")
    assert f16_to is not None
    assert "GEAR_HANDLE == 0" in f16_to.steps[0].telemetry_checks
    assert f16_ld is not None
    assert "GEAR_HANDLE == 1" in f16_ld.steps[0].telemetry_checks
    a4_to = find_workflow_spec("takeoff", "A-4E-C")
    f22_to = find_workflow_spec("takeoff", "F-22A")
    assert a4_to is not None
    assert "mechanical.gear.value < 0.1" in a4_to.steps[0].telemetry_checks
    assert f22_to is not None
    assert "mechanical.gear.value < 0.1" in f22_to.steps[0].telemetry_checks

    # Bare-string clickabledata (A-4E-C format) + Saved Games lookup (F-22A)
    raw = 'elements["PNT_8"] = default_2_position_tumb("Landing Gear Handle", 1, 3001, 8)\n'
    parsed = parse_clickabledata(raw)
    assert len(parsed) == 1
    assert parsed[0].element_name == "PNT_8"
    sg = tmp_path / "SavedGames"
    f22_click = sg / "Mods" / "aircraft" / "f-22a" / "Cockpit" / "Scripts" / "clickabledata.lua"
    f22_click.parent.mkdir(parents=True)
    f22_click.write_text(raw, encoding="utf-8")
    assert len(highlight.load_aircraft_clickable(tmp_path / "Install", "F-22A", sg)) == 1


def test_workflow_reply_handles_missing_workflow_gracefully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        dcs_tools,
        "get_workflow",
        lambda *_a: (_ for _ in ()).throw(InvalidInputError("No workflow matching 'cold_start'.")),
    )
    assert "No workflow matching" in slash_commands._workflow_reply(tmp_path, "cold_start")


def test_step_tool_pins_live_aircraft_for_search_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    seen: list[dict[str, Any]] = []

    def fake_call(_p: Path, _n: str, args: dict[str, Any]) -> dict[str, Any]:
        seen.append(args)
        return {"aircraft": args["aircraft"], "commands": []}

    monkeypatch.setattr(sim_assistant, "call", fake_call)
    # 1. Live Su-33 overrides guessed F-15C when user didn't mention F-15C
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "Su-33", "session": "s1"})
    sim_assistant._step_tool(
        store,
        store.settings(),
        {
            "function": {
                "name": "search_commands",
                "arguments": '{"query":"flaps","aircraft":"F-15C"}',
            }
        },
        "k",
        False,
        {},
        threading.Event(),
        user_text="Extend flaps to landing",
    )
    assert seen[-1]["aircraft"] == "Su-33"
    # 1b. Explicit user mention of F-16 while sitting in Hornet preserves F-16C_50
    monkeypatch.setattr(
        dcs_tools, "identity", lambda _p: {"aircraft": "FA-18C_hornet", "session": "s1"}
    )
    sim_assistant._step_tool(
        store,
        store.settings(),
        {
            "function": {
                "name": "search_commands",
                "arguments": '{"query":"master arm","aircraft":"F-16C_50"}',
            }
        },
        "k",
        False,
        {},
        threading.Event(),
        user_text="What is the F-16 master arm command?",
    )
    assert seen[-1]["aircraft"] == "F-16C_50"
    assert not sim_assistant._is_live_observation(
        "read_telemetry", {"fields": {"SW": {"state": "stale", "value": 1}}}
    )
    assert sim_assistant._is_live_observation(
        "read_telemetry", {"fields": {"SW": {"state": "fresh", "value": 1}}}
    )
    # 2. Empty live aircraft keeps explicit aircraft
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "", "session": "s1"})
    sim_assistant._step_tool(
        store,
        store.settings(),
        {
            "function": {
                "name": "search_commands",
                "arguments": '{"query":"flaps","aircraft":"F-15C"}',
            }
        },
        "k",
        False,
        {},
        threading.Event(),
    )
    assert seen[-1]["aircraft"] == "F-15C"
    # 3. Offline error keeps explicit aircraft
    monkeypatch.setattr(
        dcs_tools,
        "identity",
        lambda _p: (_ for _ in ()).throw(InvalidInputError("offline")),
    )
    sim_assistant._step_tool(
        store,
        store.settings(),
        {
            "function": {
                "name": "search_commands",
                "arguments": '{"query":"flaps","aircraft":"F-15C"}',
            }
        },
        "k",
        False,
        {},
        threading.Event(),
    )
    assert seen[-1]["aircraft"] == "F-15C"


def test_catalog_actions_delta_stream_sends_after_live_aircraft_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = bios.definitions(tmp_path)
    folder.mkdir(parents=True)
    docs: dict[str, Any] = {
        "AircraftAliases": {"F-16C_50": ["Test"]},
        "Test": {
            "Panel": {
                "MMC_PWR_SW": {
                    "identifier": "MMC_PWR_SW",
                    "control_type": "selector",
                    "inputs": [{"interface": "set_state", "max_value": 1}],
                    "outputs": [{"type": "integer", "address": 20, "mask": 1, "max_value": 1}],
                }
            }
        },
        "MetadataStart": {
            "Metadata": {
                "_ACFT_NAME": {
                    "identifier": "_ACFT_NAME",
                    "outputs": [{"type": "string", "address": 0, "max_length": 8}],
                }
            }
        },
        "MetadataEnd": {},
    }
    for name, doc in docs.items():
        (folder / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")

    sent: list[str] = []
    clock = [10.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(catalog_actions, "_send", lambda i, w: sent.append(f"{i} {w}"))
    monkeypatch.setattr(catalog_actions, "live_session", lambda *_a: "s1")

    def read(
        _seconds: float, _transport: str, observe: Callable[[ExportMemory], bool]
    ) -> tuple[ExportMemory, int]:
        mem = ExportMemory()
        mem.apply(b"\0\0\x08\0F-16C_50", received_at=10.0)
        # First call before delta_grace -> does not send yet
        assert observe(mem) is False
        assert sent == []
        # Advance past delta_grace (0.6s) with fresh aircraft name, still unobserved switch
        clock[0] = 10.7
        mem.apply(b"\0\0\x08\0F-16C_50", received_at=10.7)
        assert observe(mem) is False
        assert sent == ["MMC_PWR_SW 1"]
        # Post-send delta update confirms the new switch position!
        clock[0] = 10.9
        mem.apply(b"\x14\0\x02\0\x01\0", received_at=10.9)
        assert observe(mem) is True
        return mem, 3

    monkeypatch.setattr(catalog_actions, "read_dcsbios", read)
    res = catalog_actions.execute(tmp_path, "F-16C_50", "MMC_PWR_SW", "set_state", 1, True)
    assert res["sent"] is True
    assert res["confirmed"] is True
    assert res["observed"] == 1


class _ScriptedSocket:
    """Barrier-synchronized in-memory TCP socket stub for deterministic BiosMirror tests."""

    def __init__(
        self, chunks: list[bytes | Exception | threading.Event | Callable[[], None]]
    ) -> None:
        self._chunks = list(chunks)
        self.closed = False

    def settimeout(self, _timeout: float) -> None:
        pass

    def recv(self, _size: int) -> bytes:
        while self._chunks:
            item = self._chunks.pop(0)
            if isinstance(item, threading.Event):
                item.wait(5.0)
                continue
            if callable(item):
                item()
                continue
            if isinstance(item, Exception):
                raise item
            return item
        return b""

    def close(self) -> None:
        self.closed = True


def _frame(writes: bytes) -> bytes:
    return FRAME_SYNC + writes + FRAME_SYNC


def test_bios_mirror_lifecycle_and_session_reset() -> None:
    # Deterministic barrier-synchronized connect retry, timeout, frame, NONE reset, OSError, stop.
    acft_write = b"\x00\x00\x0a\x00F-16C_50\x00\x00"
    sw_write = b"\x14\x00\x02\x00\x01\x00"
    none_write = b"\x00\x00\x06\x00NONE\x00\x00"
    release_none = threading.Event()
    entered_third_sock = threading.Event()
    release_stop = threading.Event()
    socks: list[Any] = [
        OSError("not listening yet"),
        _ScriptedSocket(
            [
                TimeoutError(),
                b"junk",
                _frame(acft_write + sw_write),
                release_none,
                _frame(none_write),
            ]
        ),
        _ScriptedSocket([OSError("peer reset")]),
        _ScriptedSocket([entered_third_sock.set, release_stop, TimeoutError()]),
    ]
    calls = 0

    def fake_connect(_addr: tuple[str, int], _timeout: float) -> Any:
        nonlocal calls
        calls += 1
        item = socks.pop(0) if socks else _ScriptedSocket([b""])
        if isinstance(item, Exception):
            raise item
        return item

    mirror = bios_mirror.BiosMirror(connect_fn=fake_connect, retry_delay=0.005)
    try:
        mem, frames = mirror.observe_stream("s1", "F-16C_50", 5.0, lambda m: m.u16(20) == 1)
        assert frames >= 1
        assert mem.u16(20) == 1
        release_none.set()
        assert entered_third_sock.wait(5.0)
        stop_ev = threading.Event()
        stop_ev.set()
        mem2, frames2 = mirror.observe_stream("s2", "F-16C_50", 0.5, lambda _m: False, stop_ev)
        assert frames2 == 0
        assert mem2.u16(20) is None
        mirror.observe_stream("s2", "F-16C_50", 0.01, lambda _m: False)
        mirror.ensure("s2", "F-16C_50")
        release_stop.set()
    finally:
        mirror.stop()
    mirror.stop()
    assert calls >= 4

    bios_mirror.stop_mirror()
    m_single = bios_mirror.get_mirror()
    assert bios_mirror.get_mirror() is m_single
    bios_mirror.stop_mirror()
    bios_mirror.stop_mirror()


def test_bios_mirror_live_catalog_and_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = bios.definitions(tmp_path)
    folder.mkdir(parents=True)
    docs: dict[str, Any] = {
        "AircraftAliases": {"F-16C_50": ["Test"]},
        "Test": {
            "Panel": {
                "MMC_PWR_SW": {
                    "identifier": "MMC_PWR_SW",
                    "control_type": "selector",
                    "inputs": [{"interface": "set_state", "max_value": 1}],
                    "outputs": [{"type": "integer", "address": 20, "mask": 1, "max_value": 1}],
                }
            }
        },
        "MetadataStart": {
            "Metadata": {
                "_ACFT_NAME": {
                    "identifier": "_ACFT_NAME",
                    "outputs": [{"type": "string", "address": 0, "max_length": 24}],
                }
            }
        },
        "MetadataEnd": {},
    }
    for name, doc in docs.items():
        (folder / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")

    # Reject NaN / inf / out-of-range snapshot durations before mirror wait
    for bad_seconds in (float("nan"), float("inf"), float("-inf"), 0.0, -1.0, 60.1):
        with pytest.raises(InvalidInputError, match="duration"):
            bios.snapshot(
                tmp_path, "F-16C_50", ["MMC_PWR_SW"], seconds=bad_seconds, transport="tcp"
            )

    acft_write = b"\x00\x00\x0a\x00F-16C_50\x00\x00"
    sw_write = b"\x14\x00\x02\x00\x01\x00"
    frozen_now = 100.0
    monkeypatch.setattr("dcsctl.adapters.bios.time.monotonic", lambda: frozen_now)
    monkeypatch.setattr("dcsctl.adapters.catalog_actions.time.monotonic", lambda: frozen_now)
    live_mem = ExportMemory()
    live_mem.apply(acft_write + sw_write, received_at=frozen_now)

    class _FakeMirror:
        def observe_stream(
            self,
            _s: str,
            _a: str,
            _sec: float,
            obs: Callable[[ExportMemory], bool],
            _stop: threading.Event | None = None,
        ) -> tuple[ExportMemory, int]:
            obs(live_mem)
            return live_mem, 1

    monkeypatch.setattr(catalog_actions, "get_mirror", _FakeMirror)
    monkeypatch.setattr(bios, "get_mirror", _FakeMirror)
    monkeypatch.setattr(catalog_actions, "live_session", lambda *_a: "s1")
    monkeypatch.setattr(bios, "bridge_status", lambda *_a: {"session": "s1"})
    monkeypatch.setattr(catalog_actions, "_send", lambda *_a: None)
    res = catalog_actions.execute(tmp_path, "F-16C_50", "MMC_PWR_SW", "set_state", 1, True)
    assert res["confirmed"] is True
    assert res["observed"] == 1
    snap = bios.snapshot(
        tmp_path, "F-16C_50", ["MMC_PWR_SW"], transport="tcp", wait_for_fields=True
    )
    fields = snap["fields"]
    assert isinstance(fields, dict)
    assert fields["MMC_PWR_SW"] == {
        "state": "fresh",
        "value": 1,
        "description": "",
        "age_seconds": 0.0,
    }
    snap2 = bios.snapshot(
        tmp_path, "F-16C_50", ["MMC_PWR_SW"], seconds=60.0, transport="tcp", wait_for_fields=False
    )
    assert snap2["frames"] == 1
    stale_mem = ExportMemory()
    stale_mem.apply(acft_write + sw_write, received_at=frozen_now - 5.0)
    live_mem = stale_mem
    snap3 = bios.snapshot(
        tmp_path, "F-16C_50", ["MMC_PWR_SW"], transport="tcp", wait_for_fields=True
    )
    assert snap3["aircraft"] == "F-16C_50"
    assert isinstance(snap3["fields"], dict)
    f3 = snap3["fields"]["MMC_PWR_SW"]
    assert isinstance(f3, dict)
    assert f3["state"] == "stale"
    assert (
        bios.snapshot(tmp_path, "F-16C_50", [], transport="tcp", wait_for_fields=True)["frames"]
        == 1
    )

    # Newer metadata on the TCP mirror still leaves an unrefreshed switch (>1s old) stale
    mirror_mem = ExportMemory()
    mirror_mem.apply(acft_write + sw_write, received_at=frozen_now - 4.0)
    mirror_mem.apply(acft_write, received_at=frozen_now)
    live_mem = mirror_mem
    snap4 = bios.snapshot(
        tmp_path, "F-16C_50", ["MMC_PWR_SW"], transport="tcp", wait_for_fields=True
    )
    assert isinstance(snap4["fields"], dict)
    f4 = snap4["fields"]["MMC_PWR_SW"]
    assert isinstance(f4, dict)
    assert f4["state"] == "stale"


def test_new_flows_aircraft_split_fc3_titles_and_dcs_runtime_tmp_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert action_grounding_flow(
        "Extend flaps to landing", "Extend flaps to landing and confirm climb rate.", False
    ).startswith("No cockpit command")
    assert action_grounding_flow("lower gear", "Need clarification.", False) == ""
    assert workflow_family_flow("raptor", "cold_start") is not None
    assert workflow_family_flow("raptor", "nonexistent_xyz") is None
    f86_flow = workflow_family_flow("F-86F_FC", "cold_start")
    assert f86_flow is not None
    assert all("RPM.right" not in c for s in f86_flow.steps for c in s.telemetry_checks)
    assert split_aircraft_query("viper cold_start") == ("viper", "cold_start")
    assert split_aircraft_query("cold_start") == ("", "cold_start")
    assert split_aircraft_query("   ") == ("", "")

    # FC3 active-aircraft title rendering
    su33 = dcs_tools.get_workflow(tmp_path, "takeoff", "Su-33")
    assert su33["title"].startswith("Su-33 (FC3)")
    assert dcs_tools.get_workflow(tmp_path, "cold_start", "A-4E-C")["workflow_id"] == "cold_start"
    assert dcs_tools.get_workflow(tmp_path, "cold_start", "F-22A")["workflow_id"] == "cold_start"

    # Saved Games keybinds + _default_lua_paths for F-16C, F-5E, F-86, A-4E-C
    sg = tmp_path / "sg"
    (sg / "Mods/aircraft/A-4E-C/Input/keyboard").mkdir(parents=True)
    (sg / "Mods/aircraft/A-4E-C/Input/keyboard/default.lua").write_text(
        "{combos = {{key = 'G'}}, name = _('Landing Gear')}\n", encoding="utf-8"
    )
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: (_ for _ in ()).throw(OSError("none")))
    kb = dcs_tools.load_keybind_map(sg, "A-4E-C")
    assert "landing gear" in kb
    assert dcs_tools._default_lua_paths(tmp_path, "F-16C_50", sg) == []
    assert dcs_tools._default_lua_paths(tmp_path, "F-5E-3_FC") == []
    assert dcs_tools._default_lua_paths(tmp_path, "F-86F_FC") == []
    assert dcs_tools.load_keybind_map(sg, "F-16C_50") == {}
    assert dcs_tools.load_keybind_map(sg, "F-5E-3_FC") == {}
    assert dcs_tools.load_keybind_map(sg, "F-86F_FC") == {}

    # dcs_runtime.send_request retries once when status.txt.tmp is present
    folder = tmp_path / "dcsctl"
    folder.mkdir()
    (folder / "status.txt.tmp").write_text("pending", encoding="utf-8")
    (folder / "status.txt").write_text(
        "protocol=1\nsession=s1\nrequest_seq=1\nreal_time=5.0\n", encoding="utf-8"
    )
    statuses = iter(
        [{}, {"protocol": "1", "session": "s1", "request_seq": "1", "real_time": "5.0"}]
    )
    monkeypatch.setattr(dcs_runtime, "bridge_status", lambda _p: next(statuses))
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.sleep", lambda _s: None)
    assert dcs_runtime.send_request(tmp_path, "unpause") == 2

    # _bindings_reply & _workflow_reply cached TSV fallback + Saved Games fallback without registry
    (folder / "catalog-CUSTOMX.tsv").write_text("1\ts1\tCUSTOMX\n", encoding="utf-8")
    monkeypatch.setattr(
        dcs_tools,
        "search_bindings",
        lambda _p, q, ac="": {"aircraft": ac or "X", "controls": []},
    )
    assert "no matching" in slash_commands._bindings_reply(tmp_path, "CUSTOMX gear")
    monkeypatch.setattr(
        dcs_tools,
        "list_workflows",
        lambda _p, ac="": {"aircraft": ac or "X", "workflows": []},
    )
    assert "Workflows (CUSTOMX)" in slash_commands._workflow_reply(tmp_path, "CUSTOMX")


def test_saved_games_coach_bios_freshness_and_fc2024_keybind_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sg = tmp_path / "sg"
    (sg / "Mods/aircraft/f-22a/Cockpit/Scripts").mkdir(parents=True, exist_ok=True)
    (sg / "Mods/aircraft/f-22a/Cockpit/Scripts/clickabledata.lua").write_text(
        'elements["BATTERY_PNT"] = default_2_position_tumb("Battery", 1, 3001, 1)\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(dcs_runtime, "find_install", lambda: (_ for _ in ()).throw(OSError("none")))
    monkeypatch.setattr(highlight, "send_highlight", lambda *_a: None)
    monkeypatch.setattr(highlight, "clear_highlight", lambda *_a: None)
    monkeypatch.setattr("dcsctl.adapters.coach.send_highlight", lambda *_a: None)
    monkeypatch.setattr("dcsctl.adapters.coach.clear_highlight", lambda *_a: None)
    boxed = slash_commands._backseater_slash(sg, "F-22A", "where", "battery")
    assert boxed is not None
    assert "BATTERY_PNT" in boxed
    coached = slash_commands._coach_slash(sg, ("k", "c"), "F-22A", "s1", "cold_start")
    assert "F-22A Raptor Cold Start" in coached
    # Stale or wrong-session BIOS readings must not advance coach
    monkeypatch.setattr(
        dcs_tools,
        "observe",
        lambda *_a: {"session": "wrong", "fields": {"MAIN_PWR_SW": {"state": "fresh", "value": 2}}},
    )
    slash_commands._coach_slash(sg, ("k", "c2"), "F-16C_50", "s1", "cold_start")
    monkeypatch.setattr(
        "dcsctl.adapters.flight_observation.snapshot",
        lambda *_a: {"fields": {"engine.RPM.left": 61.0}},
    )
    stayed = slash_commands._coach_slash(sg, ("k", "c2"), "F-16C_50", "s1", "next")
    assert stayed.startswith("Step 1/")
    monkeypatch.setattr(
        dcs_tools,
        "observe",
        lambda *_a: {"session": "s1", "fields": {"MAIN_PWR_SW": {"state": "stale", "value": 2}}},
    )
    stayed2 = slash_commands._coach_slash(sg, ("k", "c2"), "F-16C_50", "s1", "next")
    assert stayed2.startswith("Step 1/")
    # FC2024 default.lua never mixes full-fidelity F-5E shortcuts
    (tmp_path / "Mods/aircraft/F-5E/Input/keyboard").mkdir(parents=True)
    ff_f5 = tmp_path / "Mods/aircraft/F-5E/Input/keyboard/default.lua"
    ff_f5.write_text("x", encoding="utf-8")
    assert ff_f5 not in dcs_tools._default_lua_paths(tmp_path, "F-5E-3_FC")

    # load_keybind_map tolerates unreadable default.lua without raising OSError
    (sg / "Mods/aircraft/A-4E-C/Input/keyboard").mkdir(parents=True, exist_ok=True)
    bad_lua = sg / "Mods/aircraft/A-4E-C/Input/keyboard/default.lua"
    bad_lua.write_text("x", encoding="utf-8")
    orig_read = Path.read_text

    def flaky_read(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == bad_lua:
            raise OSError("locked")
        return orig_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky_read)
    assert dcs_tools.load_keybind_map(sg, "A-4E-C") == {}


def test_semantic_guard_round3_and_round4_regressions() -> None:
    # Semantic guard regression cases (Round-3 & Round-4 hardening)
    assert (
        semantic_guard.is_destructive_request(
            "turn on the battery, then cut off the fuel", "Fuel Shut-Off Valve"
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request("landing lights on", "Fuel Cut-Off")
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request("set the fuel selector", "Fuel Cut-Off")
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request("close the fuel valve", "Fuel Shut-Off Valve")
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "shut off the landing lights after engine start", "Landing Lights"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request("open the fuel shut-off valve", "Fuel Shut-Off Valve")
        == ""
    )
    assert (
        semantic_guard.check_action_grounding(
            "What does ENGAGED mean on this indicator?",
            "Engaged means the system is active.",
            False,
        )
        == ""
    )
    assert semantic_guard.check_action_grounding(
        "Could you lower the gear?", "The gear is now in the down position.", False
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_live_state_grounding(
            "What fuel grades are available for this aircraft?",
            "JP-8 and Jet A-1 are supported.",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "How much fuel is available?", "You have 4000 lbs.", False
        )
        != ""
    )
    # Round-4 guard regressions
    assert semantic_guard.check_action_grounding(
        "Lower the gear, then tell me what is next",
        "The gear is now in the down position.",
        False,
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_live_state_grounding(
            "Is hydraulic pressure available right now?",
            "Yes, hydraulic pressure is normal.",
            False,
        )
        != ""
    )
    assert (
        semantic_guard.is_destructive_request("Cut off the left engine", "ENGINE FEED Knob")
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "turn on the fuel pump and turn off the engine", "Fuel Shut-Off Valve"
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request("turn off the engine anti-ice", "Engine Anti-Ice")
        == ""
    )
    assert (
        semantic_guard.is_destructive_request("turn off the engine bleed", "Engine Bleed Air") == ""
    )
    assert (
        semantic_guard.is_destructive_request("turn on the shut-off valve", "Fuel Shut-Off Valve")
        == ""
    )
    assert (
        semantic_guard.is_destructive_request("Fuel Shut-Off Valve ON", "Fuel Shut-Off Valve") == ""
    )
    assert (
        semantic_guard.is_destructive_request("start the P-51D cold start", "Fuel Shut-Off Valve")
        == "destructive_command_blocked"
    )
    # Round-5 guard regressions
    assert (
        semantic_guard.check_action_grounding(
            "Could you explain what ENGAGED means on this indicator?",
            "Engaged means the system is active.",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.check_action_grounding(
            "Open the canopy before or after engine start?",
            "Before engine start.",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What is the maximum internal fuel capacity available on this aircraft?",
            "Internal fuel capacity is 7,000 lbs.",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Shut off the left fuel boost pump", "Left Fuel Boost Pump"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Turn off the left engine generator", "Left Engine Generator"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request("close the fuel shut-off valve", "Fuel Control")
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "Open the fuel shut-off valve before turning off the landing lights",
            "Fuel Shut-Off Valve",
        )
        == ""
    )
    # Round-6 guard regressions
    assert semantic_guard.check_action_grounding(
        "Please lower the gear and explain why",
        "The gear is now in the down position.",
        False,
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "Lower the gear, please?", "Done.", False
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_live_state_grounding(
            "Is fuel available in the specified tank?", "Yes, it has 500 lb.", False
        )
        != ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Turn the fuel shut-off valve fully open", "Fuel Shut-Off Valve"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Open the fuel shut-off valve, then close it", "Fuel Shut-Off Valve"
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "start the P-51D cold start", "Fuel Shut-Off Valve", 1
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "start the P-51D cold start", "Fuel Shut-Off Valve", 0
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "Shut off the left fuel boost pump", "ENGINE FEED Knob"
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "Shut off the left fuel boost pump", "FUEL MASTER Switch"
        )
        == "destructive_command_blocked"
    )
    # Round-7 guard regressions
    assert semantic_guard.check_action_grounding("Are my flaps down?", "Flaps down.", False) == ""
    assert (
        semantic_guard.check_action_grounding(
            "Please set the radio frequency", "Which frequency should I use?", False
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What is the maximum fuel tank capacity available?",
            "Maximum tank capacity is 7,000 lb.",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.check_command_semantics(
            "On approach, set flaps to half", "FLAP Switch - HALF", "set_state"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Move the engine feed knob from OFF to NORMAL", "ENGINE FEED Knob"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Turn the fuel shut-off valve fully open", "Fuel Shut-Off Valve", 0
        )
        == "destructive_command_blocked"
    )


def test_semantic_guard_round8_regressions() -> None:
    # Round-8 guard regressions
    assert semantic_guard.check_action_grounding(
        "lower gear", "The gear is now in the down position. Anything else?", False
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "Check my altitude and lower the gear",
        "The gear is now in the down position.",
        False,
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "Could you lower the gear?", "Gear down.", False
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_command_semantics(
            "Set landing flaps", "FLAP Switch - HALF", "set_state"
        )
        == "flap_mode_mismatch"
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "Is fuel available in the center tank or only in external stores?",
            "Center tank has 500 lb.",
            False,
        )
        != ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Move the engine feed knob from NORMAL to OFF", "ENGINE FEED Knob"
        )
        == "destructive_command_blocked"
    )
    # Round-9 guard regressions
    assert (
        semantic_guard.check_action_grounding(
            "set the radio frequency", "Should the radio be set to 251 MHz?", False
        )
        == ""
    )
    assert semantic_guard.check_action_grounding("Are the flaps down?", "Flaps down.", False) == ""
    assert semantic_guard.check_action_grounding("Is the gear down?", "Gear down.", False) == ""
    assert (
        semantic_guard.check_action_grounding(
            "Are my flaps down and set to landing?", "Yes, the flaps are set to landing.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_action_grounding(
            "Help me with radio setup",
            "The standby frequency is set to 121.5 MHz in this example.",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "Is a maximum fuel capacity of 7,000 lb available on this aircraft?",
            "Yes, internal capacity is 7,000 lb.",
            False,
        )
        == ""
    )
    assert semantic_guard.check_command_semantics("Retract landing flaps", "Flaps Up", "bind") == ""
    assert (
        semantic_guard.is_destructive_request(
            "Move the engine feed knob from the OFF position to its NORMAL setting",
            "ENGINE FEED Knob",
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Set engine feed to NORMAL after I turn off ground power", "ENGINE FEED Knob"
        )
        == ""
    )
    # Round-10 guard regressions
    assert semantic_guard.check_action_grounding(
        "Check my radio and set to 251 MHz", "The radio is set to 251 MHz.", False
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "Is the radio on? Set the frequency to 251 MHz.",
        "The frequency is set to 251 MHz.",
        False,
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "Set the radio to 251 MHz for setup", "Set the radio to 251 MHz for setup.", False
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "set the radio frequency", "The radio is set to 251 MHz. Anything else?", False
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "arm master arm", "Master arm is on. Anything else?", False
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_live_state_grounding(
            "Is the engine RPM above maximum?", "No, RPM is at 87%.", False
        )
        != ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What fuel types are available for this aircraft?", "JP-8 or Jet A-1.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_command_semantics(
            "Set landing flaps before startup", "FLAP Switch - HALF", "set_state"
        )
        == "flap_mode_mismatch"
    )
    assert (
        semantic_guard.is_destructive_request(
            "Move the fuel master from OFF to MASTER", "Fuel Master Switch"
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Turn off the feed knob once the battery is set to ON", "ENGINE FEED Knob"
        )
        == "destructive_command_blocked"
    )
    # Round-11 guard regressions
    assert semantic_guard.check_action_grounding(
        "Could you lower the gear?",
        "The gear is now in the down position. Would you like anything else?",
        False,
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_action_grounding(
            "Set the radio frequency", "Which frequency: 251.5 or 252.5 MHz?", False
        )
        == ""
    )
    assert semantic_guard.check_action_grounding("Is the gear down", "Gear down.", False) == ""
    assert (
        semantic_guard.check_action_grounding(
            "Are the flaps down, set to landing?", "Yes, the flaps are set to landing.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What fuel types are in the tanks?", "Main tank has JP-8.", False
        )
        != ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What is the maximum airspeed below 10,000 feet?", "800 knots.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_command_semantics(
            "Set the landing gear to the retracted position", "Landing Gear Down", "bind"
        )
        == "opposite_direction"
    )
    assert (
        semantic_guard.is_destructive_request(
            "Check the engine feed, then switch it off", "ENGINE FEED Knob"
        )
        == "destructive_command_blocked"
    )
    assert (
        semantic_guard.is_destructive_request(
            "Set engine feed to NORMAL after I shut off the fuel pump", "ENGINE FEED Knob"
        )
        == ""
    )


def test_semantic_guard_round12_and_round13_regressions() -> None:
    # Round-12 guard regressions
    assert semantic_guard.check_action_grounding(
        "Is the radio on\nSet the frequency to 251 MHz",
        "The frequency is set to 251 MHz.",
        False,
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_action_grounding(
            "Check my landing gear. Is it down?", "Gear down.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_action_grounding(
            "Set the radio frequency", "You can set either radio. Which one should I use?", False
        )
        == ""
    )
    assert (
        semantic_guard.check_command_semantics(
            "Set landing flaps with the speedbrake retracted", "FLAP Switch - HALF", "set_state"
        )
        == "flap_mode_mismatch"
    )
    assert (
        semantic_guard.check_command_semantics(
            "Lower the retracted landing gear", "Landing Gear Down", "bind"
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "Is the aircraft below 50% of maximum fuel capacity?", "Yes, at 42%.", False
        )
        != ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "Is fuel capacity 7,000 lb on this aircraft?", "Yes, 7,000 lb.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What is the maximum airspeed for a fully loaded aircraft?", "600 knots.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What fuel types can be used in the tanks?", "JP-8.", False
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Set engine feed to NORMAL after that warning light goes off", "ENGINE FEED Knob"
        )
        == ""
    )
    # Round-13 guard regressions
    assert (
        semantic_guard.check_action_grounding(
            "Could you set the radio frequency?",
            "You can use either radio; for example, the standby can be\nset to 251 MHz.",
            False,
        )
        == ""
    )
    assert semantic_guard.check_action_grounding(
        "Is the radio on? Could you set it to 251 MHz?",
        "The radio is set to 251 MHz.",
        False,
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "set radio",
        "The radio is set to 251 MHz; you can transmit now. Which preset should I use next?",
        False,
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_command_semantics(
            "I need the landing gear retracted", "Landing Gear Down", "bind"
        )
        == "opposite_direction"
    )
    assert (
        semantic_guard.check_command_semantics(
            "Set the landing flaps to the retracted position", "Flaps Up", "bind"
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "Which fuel grades remain in the tanks?", "JP-8 remains.", False
        )
        != ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What is the aircraft's fuel capacity?", "7,000 lb.", False
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "What is the aircraft\u2019s fuel capacity?", "7,000 lb.", False
        )
        == ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Check the engine feed, then turn off that one", "ENGINE FEED Knob"
        )
        == "destructive_command_blocked"
    )
    # Round-14 guard regressions
    assert semantic_guard.check_action_grounding(
        "Set the radio frequency", "Done\nWhich preset should I use next?", False
    ).startswith("No cockpit command")
    assert semantic_guard.check_action_grounding(
        "Could you set the radio frequency?",
        "The radio is set to 251 MHz so it can be used now.",
        False,
    ).startswith("No cockpit command")
    assert (
        semantic_guard.check_action_grounding(
            "Set the radio frequency",
            "You can use either radio; is the standby already set to 251 MHz?",
            False,
        )
        == ""
    )
    assert (
        semantic_guard.check_live_state_grounding(
            "Is the engine's RPM higher than 90% of its maximum?", "No, 85%.", False
        )
        != ""
    )
    assert (
        semantic_guard.is_destructive_request(
            "Set engine feed to NORMAL after I turn off that warning light", "ENGINE FEED Knob"
        )
        == ""
    )
    assert (
        semantic_guard.check_command_semantics(
            "Lower the landing gear with the flaps retracted", "Landing Gear Down", "bind"
        )
        == ""
    )
    assert (
        semantic_guard.check_command_semantics(
            "Set the landing flaps to the retracted position", "FLAP Switch - HALF", "set_state"
        )
        == "flap_mode_mismatch"
    )

    # 3-position BIOS selector (e.g. FA-18C BATTERY_SW max_value=2, mask=0x1800)
    three_pos_out = BiosOutput(type="integer", address=29892, mask=6144, shift_by=11, max_value=2)
    three_pos_in = BiosInput(interface="set_state", max_value=2)
    three_pos_ctrl = BiosControl(
        identifier="BATTERY_SW",
        module="FA-18C_hornet",
        category="Electrical",
        description="Battery Switch",
        control_type="selector",
        inputs=(three_pos_in,),
        outputs=(three_pos_out,),
    )
    assert catalog_actions._output(three_pos_ctrl, three_pos_in, False) == three_pos_out


@given(
    user_text=st.text(max_size=100),
    control_label=st.text(max_size=80),
    iface=st.sampled_from(["bind", "set_state", "fixed_step", "axis"]),
)
def test_check_command_semantics_domain_and_question_property(
    user_text: str, control_label: str, iface: str
) -> None:
    valid_verdicts = {
        "",
        "destructive_command_blocked",
        "question_or_negated",
        "flap_mode_mismatch",
        "opposite_direction",
    }
    res = semantic_guard.check_command_semantics(user_text, control_label, iface)
    assert res in valid_verdicts
    assert semantic_guard.check_command_semantics(user_text, control_label, iface) == res
    q = f"{user_text.replace('?', '')}?"
    q_res = semantic_guard.check_command_semantics(q, control_label, iface)
    assert q_res in {"destructive_command_blocked", "question_or_negated"}


@given(
    prefix=st.text(max_size=40),
    suffix=st.text(max_size=40),
    token=st.sampled_from(["eject", "jettison", "fire ext", "cutoff release", "cut-off release"]),
    in_label=st.booleans(),
)
def test_is_destructive_always_blocks_unconditional_tokens(
    prefix: str, suffix: str, token: str, in_label: bool
) -> None:
    if in_label:
        res = semantic_guard.is_destructive_request(prefix, f"{prefix} {token} {suffix}")
    else:
        res = semantic_guard.is_destructive_request(f"{prefix} {token} {suffix}", suffix)
    assert res == "destructive_command_blocked"


@given(user_text=st.text(max_size=120), answer_text=st.text(max_size=120))
def test_semantic_guards_invariants_when_grounded(user_text: str, answer_text: str) -> None:
    assert semantic_guard.check_action_grounding(user_text, answer_text, True) == ""
    assert semantic_guard.check_live_state_grounding(user_text, answer_text, True) == ""
    assert semantic_guard.is_destructive_request(user_text, answer_text) in {
        "",
        "destructive_command_blocked",
    }


@given(
    tool_name=st.sampled_from(["read_telemetry", "get_flight_state", "execute_command"]),
    unavailable=st.booleans(),
    field_key=st.sampled_from(["observed", "fields"]),
    entry_kind=st.sampled_from(["dict", "scalar", "non_dict_data"]),
    entry_unavail=st.booleans(),
    state=st.sampled_from(
        ["fresh", "observed", "unobserved", "stale", "unsupported", "session_mismatch"]
    ),
    value=st.one_of(
        st.none(),
        st.integers(-10, 100),
        st.floats(allow_nan=False, allow_infinity=False),
        st.text(max_size=10),
    ),
)
def test_is_live_observation_properties(
    *,
    tool_name: str,
    unavailable: bool,
    field_key: str,
    entry_kind: str,
    entry_unavail: bool,
    state: str,
    value: Any,
) -> None:
    bad_states = {"unobserved", "stale", "unsupported", "session_mismatch"}
    if tool_name != "read_telemetry":
        assert sim_assistant._is_live_observation(tool_name, {"unavailable": unavailable}) is False
        return
    if entry_kind == "non_dict_data":
        data: Any = [value]
        expected = False
    elif entry_kind == "scalar":
        data = {"FIELD": value}
        expected = (not unavailable) and (value is not None)
    else:
        data = {"FIELD": {"unavailable": entry_unavail, "state": state, "value": value}}
        expected = (
            (not unavailable)
            and (not entry_unavail)
            and (state not in bad_states)
            and (value is not None)
        )
    payload: dict[str, Any] = {"unavailable": unavailable, field_key: data}
    assert sim_assistant._is_live_observation(tool_name, payload) is expected
