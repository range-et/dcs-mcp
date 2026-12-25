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
from dcsctl.core.aircraft_modules import (
    A4E,
    F16,
    F22,
    FC3,
    module_for,
    split_aircraft_query,
)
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
from dcsctl.core.workflows import family_for_aircraft, list_workflow_specs


def test_compiled_slate_flows_and_safety_guards() -> None:
    assert command_safety_flow("pull fuel shutoff", "External Tank", "set_state") == (
        "destructive_command_blocked"
    )
    assert command_safety_flow("gear up", "LG Handle - UP", "bind") == ""
    assert tactical_divert_flow((), 0.0, 0.0, 0.0, 1.69) is None
    base = (TacticalAirbase(name="Vaziani", coalition=2, x=1852.0, y=0.0, z=0.0),)
    divert = tactical_divert_flow(base, 0.0, 0.0, 0.0, 1.69)
    assert divert is not None
    assert divert["airbase"] == "Vaziani"
    assert divert.get("fuel_sufficient") is None

    assert is_destructive_request("eject") == "destructive_command_blocked"
    assert is_destructive_request("master arm on") == ""
    assert check_command_semantics("eject", "Ejection", "bind") == "destructive_command_blocked"
    assert check_action_grounding("arm", "Master arm engaged.", True) == ""
    assert check_action_grounding("arm", "   ", False) == ""
    assert check_action_grounding("arm", "Unable to arm.", False) == ""
    assert check_action_grounding("arm", "Master arm engaged.", False).startswith(
        "No cockpit command"
    )
    assert check_action_grounding("hi", "Standing by.", False) == ""
    assert check_live_state_grounding("is master arm on?", "Master arm is ON.", False) != ""
    assert normalize_fuel_kg(None) is None
    assert normalize_fuel_kg(True) is None
    assert normalize_fuel_kg(float("nan")) is None
    assert normalize_fuel_kg(1.69) is None
    assert normalize_fuel_kg(3478.0) == 3478.0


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
    assert dcs_tools.normalize_aircraft("raptor") == "F-22A"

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
    # 1. Live Su-33 overrides guessed F-15C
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
    )
    assert seen[-1]["aircraft"] == "Su-33"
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
    """In-memory TCP socket stub for deterministic BiosMirror unit tests."""

    def __init__(self, chunks: list[bytes | Exception | threading.Event]) -> None:
        self._chunks = list(chunks)
        self.closed = False

    def settimeout(self, _timeout: float) -> None:
        pass

    def recv(self, _size: int) -> bytes:
        while self._chunks:
            item = self._chunks.pop(0)
            if isinstance(item, threading.Event):
                item.wait(1.0)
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
    # Exercise connect retry, timeout, partial bytes, frame apply, NONE reset, OSError, and EOF.
    acft_write = b"\x00\x00\x0a\x00F-16C_50\x00\x00"
    sw_write = b"\x14\x00\x02\x00\x01\x00"
    none_write = b"\x00\x00\x06\x00NONE\x00\x00"
    release_none = threading.Event()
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
    ]
    calls = 0

    def fake_connect(_addr: tuple[str, int], _timeout: float) -> Any:
        nonlocal calls
        calls += 1
        item = socks.pop(0) if socks else _ScriptedSocket([b""])
        if isinstance(item, Exception):
            raise item
        return item

    mirror = bios_mirror.BiosMirror(connect_fn=fake_connect, retry_delay=0.01)
    try:
        mem, frames = mirror.observe_stream("s1", "F-16C_50", 1.0, lambda m: m.u16(20) == 1)
        assert frames >= 1
        assert mem.u16(20) == 1
        release_none.set()
        # Wait briefly for NONE reset + reconnect OSError + EOF cycle
        mirror.observe_stream("s1", "F-16C_50", 0.15, lambda m: m.u16(20) is None)
        # Session change wipes memory; cancelled stop event exits immediately
        stop_ev = threading.Event()
        stop_ev.set()
        mem2, frames2 = mirror.observe_stream("s2", "F-16C_50", 0.5, lambda _m: False, stop_ev)
        assert frames2 == 0
        assert mem2.u16(20) is None
        # Timeout path when predicate stays False & thread reuse on same session
        mirror.observe_stream("s2", "F-16C_50", 0.03, lambda _m: False)
        mirror.ensure("s2", "F-16C_50")
    finally:
        mirror.stop()
    mirror.stop()
    assert calls >= 2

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

    acft_write = b"\x00\x00\x0a\x00F-16C_50\x00\x00"
    sw_write = b"\x14\x00\x02\x00\x01\x00"
    live_mem = ExportMemory()
    now = time.monotonic()
    live_mem.apply(acft_write + sw_write, received_at=now)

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
    assert (
        fields["MMC_PWR_SW"]
        == {
            "state": "fresh",
            "value": 1,
            "description": "",
            "age_seconds": fields["MMC_PWR_SW"]["age_seconds"],
        }
        if isinstance(fields["MMC_PWR_SW"], dict)
        else False
    )
    snap2 = bios.snapshot(
        tmp_path, "F-16C_50", ["MMC_PWR_SW"], transport="tcp", wait_for_fields=False
    )
    assert snap2["frames"] == 1
    stale_mem = ExportMemory()
    stale_mem.apply(acft_write + sw_write, received_at=now - 5.0)
    live_mem = stale_mem
    snap3 = bios.snapshot(
        tmp_path, "F-16C_50", ["MMC_PWR_SW"], transport="tcp", wait_for_fields=True
    )
    assert snap3["aircraft"] == "F-16C_50"


def test_new_flows_aircraft_split_fc3_titles_and_dcs_runtime_tmp_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert action_grounding_flow(
        "Extend flaps to landing", "Extend flaps to landing and confirm climb rate.", False
    ).startswith("No cockpit command")
    assert action_grounding_flow("lower gear", "Need clarification.", False) == ""
    assert workflow_family_flow("raptor", "cold_start") is not None
    assert workflow_family_flow("raptor", "nonexistent_xyz") is None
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

    # _bindings_reply & _workflow_reply cached TSV fallback when prefix not in split list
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
