# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit, property, and integration tests for Option B complexity gate and route_turn_flow."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl.adapters import dcs_tools
from dcsctl.adapters import sim_assistant as agent
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings
from dcsctl.core.routing_gate import (
    RouteContext,
    RouteDecision,
    build_local_prompt,
    decide_route,
    extract_route_signals,
    filter_tools_for_route,
    route_turn_flow,
)


def test_extract_route_signals_orders_direct_ahead_of_workflow() -> None:
    system = (
        "Header\n"
        "Live aircraft: P-51D (session s1). Note.\n"
        "Live aircraft: ignored-duplicate.\n"
        "Flight state: AIRBORNE, 180 kt IAS.\n"
        "Flight state: ignored-duplicate.\n"
        "Sensors: No A/A fire-control radar — optical K-14.\n"
        "- w1: Throttle Both [workflow axis {}]\n"
        "- [BLOCKED] Eject: destructive\n"
        "- d1: Landing Gear Down [Gear]\n"
    )
    ctx = extract_route_signals(system)
    assert ctx.aircraft == "P-51D (session s1)"
    assert ctx.flight_state == "Flight state: AIRBORNE, 180 kt IAS."
    assert ctx.no_aa_radar is True
    assert ctx.candidates == (
        "- d1: Landing Gear Down [Gear]",
        "- w1: Throttle Both [workflow axis {}]",
    )


def test_decide_route_all_branches_and_offline_fallback() -> None:
    c = RouteContext(aircraft="F-16C_50", candidates=("- d1: LG Handle - DN [Gear]",))
    assert decide_route("gear down", False, True, c).target == "cloud"
    assert decide_route("gear down", False, True, c).reason == "local_disabled"

    d_cmd = decide_route("gear down", True, True, c)
    assert d_cmd.target == "local"
    assert d_cmd.local_mode == "command"
    assert d_cmd.allowed_tools == ("execute_command", "escalate")

    d_pwr = decide_route("combat power", True, True, c)
    assert d_pwr.target == "local"
    assert d_pwr.local_mode == "power"
    assert d_pwr.power_mode == "combat"
    assert d_pwr.allowed_tools == ("set_power_mode", "escalate")

    assert decide_route("how do I get more power?", True, True, c).reason == "question_or_negated"
    assert decide_route("don't raise the flaps", True, True, c).reason == "question_or_negated"
    assert decide_route("dogfight mode and lock him up", True, True, c).reason == "compound_request"
    assert decide_route("gear down, flaps down now", True, True, c).reason == "compound_request"
    assert decide_route("   ", True, True, c).reason == "length_out_of_bounds"
    assert (
        decide_route(
            "please set the radar elevation knob to center right now", True, True, c
        ).reason
        == "length_out_of_bounds"
    )
    p51 = RouteContext(
        aircraft="P-51D (session s1)", no_aa_radar=True, candidates=("- t: Lock Throttle",)
    )
    assert decide_route("lock him up", True, True, p51).reason == "non_radar_safety"
    assert decide_route("enable auto countermeasures", True, True, c).reason == "ops_or_tactical"
    assert decide_route("gear down", True, True, RouteContext()).reason == "no_aircraft"
    assert decide_route("gear down", True, True, RouteContext(aircraft="F-16C_50")).reason == (
        "no_candidates"
    )
    assert decide_route("throttle 70%", True, True, c).reason == "axis_request"
    assert decide_route("flaps, gear down", True, True, c).reason == "compound_request"
    assert decide_route("do it", True, True, c).reason == "ops_or_tactical"
    assert decide_route("proceed", True, True, c).reason == "ops_or_tactical"
    assert decide_route("no", True, True, c).reason == "question_or_negated"
    assert decide_route("abort", True, True, c).reason == "question_or_negated"
    assert decide_route("is the gear down", True, True, c).reason == "question_or_negated"
    assert decide_route("check my fuel", True, True, c).reason == "question_or_negated"
    assert decide_route("combat flaps", True, True, c).local_mode == "command"
    assert decide_route("interrogate bogey", True, True, c).target == "cloud"
    assert decide_route("wings swept", True, True, c).local_mode == "command"
    assert (
        decide_route(
            "combat power",
            True,
            True,
            RouteContext(aircraft="F-16C_50", is_dcs=False, supports_power=True),
        ).reason
        == "power_preset"
    )
    assert (
        decide_route(
            "combat power",
            True,
            True,
            RouteContext(aircraft="FS-20", is_dcs=False, supports_power=False),
        ).reason
        == "non_power_sim"
    )
    assert decide_route("cut off idle", True, True, c).local_mode != "power"

    # Offline local-only (cloud_configured=False) keeps target='local' with full tools.
    off = decide_route("how do I get more power?", True, False, c)
    assert off.target == "local"
    assert off.local_mode == "none"
    assert off.reason == "local_only_question_or_negated"
    assert decide_route("throttle 70%", True, False, c).reason == "local_only_axis_request"


def test_build_local_prompt_filter_tools_and_flow() -> None:
    dp = RouteDecision(
        target="local",
        local_mode="power",
        reason="power_preset",
        power_mode="cruise",
        allowed_tools=("set_power_mode", "escalate"),
    )
    p_with_ac = build_local_prompt(dp, RouteContext(aircraft="F-16C_50"))
    assert "Aircraft: F-16C_50" in p_with_ac
    assert "Normalized mode: cruise" in p_with_ac
    assert "Aircraft:" not in build_local_prompt(dp, RouteContext())

    dc = RouteDecision(
        target="local",
        local_mode="command",
        reason="simple_imperative",
        allowed_tools=("execute_command", "escalate"),
    )
    ctx_wf = RouteContext(
        aircraft="F-16C_50",
        flight_state="Flight state: AIRBORNE",
        candidates=(
            "- d1: LG Handle - DN [workflow]",
            "- ax: Throttle Both [workflow axis {}]",
        ),
    )
    prompt_gear = build_local_prompt(dc, ctx_wf, "gear down")
    assert "LG Handle - DN" in prompt_gear
    assert "Throttle Both" not in prompt_gear
    prompt_thr = build_local_prompt(dc, ctx_wf, "throttle 70%")
    assert "Throttle Both" in prompt_thr
    prompt_minimal = build_local_prompt(
        dc, RouteContext(candidates=("- ax: Throttle Both [workflow axis {}]",)), "gear down"
    )
    assert "Throttle Both" in prompt_minimal
    assert "Aircraft:" not in prompt_minimal
    assert (
        build_local_prompt(RouteDecision(target="cloud", local_mode="none", reason="q"), ctx_wf)
        == ""
    )

    tools = agent.schemas()
    slim = filter_tools_for_route(dc, tools)
    assert [t["function"]["name"] for t in slim] == ["execute_command", "escalate"]
    assert "more_steps" not in slim[0]["function"]["parameters"]["properties"]
    exec_schema = next(t for t in tools if t["function"]["name"] == "execute_command")
    assert "more_steps" in exec_schema["function"]["parameters"]["properties"]
    # Also cover schema with more_steps and no `required` key.
    no_req_tools = [
        {"function": {"name": "execute_command", "parameters": {"properties": {"more_steps": {}}}}}
    ]
    assert (
        "more_steps"
        not in (filter_tools_for_route(dc, no_req_tools)[0]["function"]["parameters"]["properties"])
    )
    assert (
        filter_tools_for_route(RouteDecision(target="cloud", local_mode="none", reason="q"), tools)
        == tools
    )

    sys_txt = (
        "Live aircraft: F-16C_50 (session s1). Note.\n"
        "Flight state: AIRBORNE\n"
        "- d1: LG Handle - DN [Landing Gear]\n"
    )
    res = route_turn_flow("gear down", True, True, sys_txt, tools)
    assert res.decision.target == "local"
    assert res.decision.local_mode == "command"
    assert "LG Handle - DN" in res.local_system
    assert len(res.local_tools) == 2


@given(
    prefix=st.sampled_from(["how do i ", "what is ", "do not ", "don't ", "are my "]),
    tail=st.text(alphabet="abcdefghijklmnopqrstuvwxyz ", min_size=1, max_size=25),
)
def test_questions_and_negations_never_route_to_slim_local_when_cloud_ready(
    prefix: str, tail: str
) -> None:
    ctx = RouteContext(candidates=("- d1: Gear Down",))
    dec = decide_route(f"{prefix}{tail}", True, True, ctx)
    assert dec.target == "cloud"
    assert dec.local_mode == "none"


def test_option_b_gate_direct_cloud_and_local_semantic_auto_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, local_interpreter="lfm")
    )
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-16C_50",
            "session": "s1",
            "commands": [
                {"id": "flaps_up", "label": "Flaps Up", "interface": "bind", "unavailable": ""}
            ],
        },
    )
    monkeypatch.setattr(dcs_tools, "get_workflow", lambda *_a: None)

    # Complex question bypasses local LFM and goes straight to cloud (1 call, local=False).
    seen: list[tuple[bool, int]] = []

    def complete_direct(
        _m: str, _k: str, _msgs: Any, local: bool, tools: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        seen.append((local, len(tools or ())))
        return {"content": "Check RPM and unload AoA."}

    monkeypatch.setattr(agent, "_complete", complete_direct)
    assert "RPM" in agent.reply(
        store, store.new_chat(), "how do I squeeze more power?", "key", threading.Event()
    )
    assert seen == [(False, len(agent.schemas()) - 1)]

    # Local semantic error ("flaps copmbat" -> Flaps Up) auto-escalates to cloud.
    seen.clear()
    execute_spy = MagicMock(return_value="sent")
    monkeypatch.setattr(dcs_tools, "execute", execute_spy)

    def complete_semantic_escalate(
        _m: str, _k: str, _msgs: Any, local: bool, tools: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        seen.append((local, len(tools or ())))
        if local:
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "l1",
                        "type": "function",
                        "function": {
                            "name": "execute_command",
                            "arguments": json.dumps({"command_id": "flaps_up", "value": None}),
                        },
                    }
                ],
            }
        return {"content": "Combat flaps are not supported on F-16C."}

    monkeypatch.setattr(agent, "_complete", complete_semantic_escalate)
    out = agent.reply(store, store.new_chat(), "flaps copmbat", "key", threading.Event())
    assert "not supported" in out
    assert execute_spy.call_count == 0
    assert seen[0] == (True, 2)
    assert seen[1][0] is False

    # Local ValueError during execute keeps cid in discovered and auto-escalates to Cloud.
    seen.clear()
    exec_calls: list[Any] = []

    def exec_fail_once(_s: Any, cid: str, val: Any, *_a: Any, **_kw: Any) -> str:
        exec_calls.append((cid, val))
        if val == "bad":
            raise ValueError("invalid value")
        return f"executed:{cid}"

    monkeypatch.setattr(dcs_tools, "execute", exec_fail_once)

    def complete_val_escalate(
        _m: str, _k: str, _msgs: Any, local: bool, tools: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        seen.append((local, len(tools or ())))
        return {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "v1",
                    "type": "function",
                    "function": {
                        "name": "execute_command",
                        "arguments": json.dumps(
                            {"command_id": "flaps_up", "value": "bad" if local else None}
                        ),
                    },
                }
            ],
        }

    monkeypatch.setattr(agent, "_complete", complete_val_escalate)
    assert (
        agent.reply(store, store.new_chat(), "flaps up", "key", threading.Event())
        == "executed:flaps_up"
    )
    assert exec_calls == [("flaps_up", "bad"), ("flaps_up", None)]
    assert seen[0] == (True, 2)
    assert seen[1][0] is False

    # Local-only mode (key == '') falls back from slim 2-tool to full local on semantic error.
    seen.clear()
    turn_idx = [0]

    def complete_slim_to_full(
        _m: str, _k: str, _msgs: Any, local: bool, tools: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        seen.append((local, len(tools or ())))
        turn_idx[0] += 1
        if turn_idx[0] == 1:
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "s1",
                        "type": "function",
                        "function": {
                            "name": "execute_command",
                            "arguments": json.dumps({"command_id": "flaps_up", "value": None}),
                        },
                    }
                ],
            }
        return {"content": "No combat flaps on F-16C."}

    monkeypatch.setattr(agent, "_complete", complete_slim_to_full)
    assert "No combat flaps" in agent.reply(
        store, store.new_chat(), "flaps copmbat", "", threading.Event()
    )
    assert seen[0] == (True, 2)
    second_local, second_tool_count = seen[1]
    assert second_local is True
    assert second_tool_count > 2


def test_option_b_cloud_value_error_and_executed_local_only_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-16C_50",
            "session": "s1",
            "commands": [
                {"id": "flaps_up", "label": "Flaps Up", "interface": "bind", "unavailable": ""}
            ],
        },
    )
    monkeypatch.setattr(dcs_tools, "get_workflow", lambda *_a: None)

    # Non-local (cloud) ValueError returns terminal "Command not confirmed".
    monkeypatch.setattr(dcs_tools, "execute", MagicMock(side_effect=ValueError("bad cloud arg")))
    monkeypatch.setattr(
        agent,
        "_complete",
        lambda *_a: {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "cv1",
                    "type": "function",
                    "function": {
                        "name": "execute_command",
                        "arguments": json.dumps({"command_id": "flaps_up", "value": None}),
                    },
                }
            ],
        },
    )
    store.save_settings(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, local_interpreter="none")
    )
    assert "Command not confirmed: bad cloud arg" in agent.reply(
        store, store.new_chat(), "flaps up", "key", threading.Event()
    )

    # Local-only turn where executed is non-empty keeps messages when dropping slim mode.
    store.save_settings(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, local_interpreter="lfm")
    )
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a: "Flaps Up: sent")
    step_i = [0]

    def complete_exec_then_answer(*_a: Any) -> dict[str, Any]:
        step_i[0] += 1
        if step_i[0] == 1:
            return {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "m1",
                        "type": "function",
                        "function": {
                            "name": "execute_command",
                            "arguments": json.dumps(
                                {"command_id": "flaps_up", "value": None, "more_steps": True}
                            ),
                        },
                    }
                ],
            }
        return {"content": "Flaps up done."}

    monkeypatch.setattr(agent, "_complete", complete_exec_then_answer)
    assert "Flaps" in agent.reply(store, store.new_chat(), "flaps up", "", threading.Event())


def test_multisim_highlight_power_and_adversarial_regression_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import cockpit_ops, flight_engineer, sim_registry  # noqa: PLC0415
    from dcsctl.core.assists import FlightContext, ThreatState  # noqa: PLC0415
    from dcsctl.core.errors import DcsctlError, InvalidInputError  # noqa: PLC0415
    from dcsctl.core.semantic_guard import is_destructive_request  # noqa: PLC0415

    # C4: Throttle - OFF / idle cutoff / cut throttle are destructive; Throttle - IDLE is allowed.
    assert is_destructive_request("throttle off", "Throttle - OFF") == "destructive_command_blocked"
    assert is_destructive_request("idle", "Throttle - OFF") == "destructive_command_blocked"
    assert is_destructive_request("cut throttle", "Throttle") == "destructive_command_blocked"
    assert is_destructive_request("idle", "Throttle - IDLE") == ""

    # H1: All 9 non-A/A-radar DCS aircraft are flagged no_aa_radar=True.
    for ac in (
        "P-51D",
        "P-51D-30-NA",
        "TF-51D",
        "F-86F_FC",
        "MiG-15bis_FC",
        "A-4E-C",
        "A-10A",
        "Su-25",
        "Su-25T",
    ):
        assert extract_route_signals(f"Live aircraft: {ac} (session s1).").no_aa_radar is True
    assert extract_route_signals("Live aircraft: F-16C_50 (session s1).").no_aa_radar is False

    # H4: highlight_switch falls back cleanly to optional sim_registry when DCS is offline.
    monkeypatch.setattr(dcs_tools, "identity", MagicMock(side_effect=InvalidInputError("offline")))
    with pytest.raises(InvalidInputError):
        cockpit_ops.highlight_switch(tmp_path, "master arm", enabled_sims=("dcs",))
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {
            "aircraft": "F-16C_50",
            "commands": [{"label": "Master Arm", "bindings": ["Shift+M"]}],
        },
    )
    hl_ok = cockpit_ops.highlight_switch(tmp_path, "master arm", enabled_sims=("dcs", "bms"))
    assert "has no clickable 3D switches" in hl_ok
    assert "Shift+M" in hl_ok
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {"aircraft": "FS-20", "commands": []},
    )
    assert "No 3D switch or binding match" in cockpit_ops.highlight_switch(
        tmp_path, "xyz", enabled_sims=("nuclear_option",)
    )
    monkeypatch.setattr(sim_registry, "list_active_sim_controls", lambda *_a, **_k: None)
    with pytest.raises(DcsctlError):
        cockpit_ops.highlight_switch(tmp_path, "xyz", enabled_sims=("bms",))

    # H4: execute_power_mode falls back cleanly to active BMS sim when DCS is offline.
    stop = threading.Event()
    bms_settings = ChatSettings(
        dcs_dir=str(tmp_path), cockpit_commands=True, enabled_sims=("dcs", "bms")
    )
    monkeypatch.setattr(sim_registry, "active_optional_sim", lambda _s: None)
    with pytest.raises(DcsctlError):
        flight_engineer.execute_power_mode(bms_settings, "combat power", stop)
    with pytest.raises(DcsctlError):
        flight_engineer.execute_power_mode(
            ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, enabled_sims=("dcs",)),
            "combat power",
            stop,
        )
    fake_plug = MagicMock(display_name="Falcon BMS")
    monkeypatch.setattr(
        sim_registry,
        "active_optional_sim",
        lambda _s: (
            fake_plug,
            FlightContext(sim="bms", aircraft="F-16C_50", session="bms-1", airborne=True),
            ThreatState(),
        ),
    )
    assert "no manual radiator" in flight_engineer.execute_power_mode(
        bms_settings, "radiators auto", stop
    )
    bms_sent: list[str] = []

    def _rec_bms(cid: str, *_a: Any, **_k: Any) -> str:
        bms_sent.append(cid)
        return f"sent {cid}"

    monkeypatch.setattr(sim_registry, "execute_sim_control", _rec_bms)
    combat_out = flight_engineer.execute_power_mode(bms_settings, "combat power", stop)
    assert "coarse throttle step up" in combat_out
    cruise_out = flight_engineer.execute_power_mode(bms_settings, "cruise power", stop)
    assert "coarse throttle step down" in cruise_out
    assert bms_sent == ["sim:bms:AFCoarseThrottleUp", "sim:bms:AFCoarseThrottleDown"]


def test_pass2_hybrid_live_telemetry_and_optional_sim_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dcsctl.adapters import sim_registry  # noqa: PLC0415

    assert (
        extract_route_signals(
            "Live aircraft: F-16C_50 (session bms-live).\n- sim:bms:x: P"
        ).supports_power
        is True
    )
    assert (
        extract_route_signals(
            "Live aircraft: FS-20.\n- sim:nuclear_option:gear: Gear"
        ).supports_power
        is False
    )
    sig_no = extract_route_signals("Live aircraft: FS-20 Vortex [nuclear_option] (session no-1).")
    assert sig_no.is_dcs is False
    assert sig_no.supports_power is False
    sig_bms = extract_route_signals("Live aircraft: F-16C_50 [bms] (session bms-live).")
    assert sig_bms.is_dcs is False
    assert sig_bms.supports_power is True
    assert (
        agent._context_observed_live("Engine: fuel 4800 lb, RPM 85%, AoA 4 deg.", "check my fuel")
        is True
    )
    assert (
        agent._context_observed_live(
            "Engine: fuel 4800 lb, RPM 85%, AoA 4 deg.", "what is my rpm and aoa?"
        )
        is True
    )
    assert agent._context_observed_live("Flight state: AIRBORNE.", "check my fuel") is False
    assert agent._context_observed_live("Stores: 4 missiles.", "missiles and fuel?") is False
    assert agent._context_observed_live(agent.SYSTEM, "is my gear down?") is False
    assert agent._context_observed_live(agent.SYSTEM, "is my speedbrake out?") is False

    # P3-M1: airborne Whisper 'brake lock' must NOT be rewritten to 'speed brake'.
    from dcsctl.adapters import cockpit_ops  # noqa: PLC0415

    seen_queries: list[str] = []
    monkeypatch.setattr(
        cockpit_ops,
        "live_flight_context",
        lambda _p: "Flight state: AIRBORNE, 380 kt IAS, speedbrake IN.",
    )

    def _record_list(_p: Path, q: str) -> dict[str, Any]:
        seen_queries.append(q)
        return {"session": "s1", "commands": []}

    monkeypatch.setattr(dcs_tools, "list_commands", _record_list)
    _, _, air_brk_lock, _ = agent._resolve_live_context(
        ChatSettings(dcs_dir=str(tmp_path)), "brake lock"
    )
    assert air_brk_lock is False
    assert seen_queries == ["brake lock"]

    monkeypatch.setattr(
        agent,
        "call",
        lambda _p, _n, _a: {
            "aircraft": "F-16C_50",
            "session": "offline",
            "commands": [{"id": "dcs_offline"}],
        },
    )
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {
            "aircraft": "F-16C_50",
            "session": "bms-live",
            "commands": [{"id": "sim:bms:SimStores"}],
        },
    )
    s_bms = ChatSettings(dcs_dir=str(tmp_path), enabled_sims=("dcs", "bms"))
    assert (
        agent._search_or_call(
            s_bms, "search_commands", {"query": "stores", "aircraft": "F-16C_50"}, "stores config"
        )["session"]
        == "bms-live"
    )
    assert (
        agent._search_or_call(
            s_bms,
            "search_commands",
            {"query": "stores", "aircraft": "F-16C_50"},
            "F-16 stores config",
        )["session"]
        == "bms-live"
    )
    assert (
        agent._search_or_call(
            s_bms, "search_commands", {"query": "start", "aircraft": "P-51D"}, "P-51D startup"
        )["session"]
        == "offline"
    )


def test_reply_enforces_turn_tools_allowlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(
        ChatSettings(
            dcs_dir=str(tmp_path),
            cockpit_commands=True,
            local_interpreter="lfm",
            auto_countermeasures=False,
        )
    )
    cid = store.new_chat()
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-16C_50",
            "session": "s1",
            "commands": [
                {"id": "g1", "label": "Landing Gear Down", "category": "Gear", "interface": "bind"}
            ],
        },
    )
    monkeypatch.setattr(dcs_tools, "get_workflow", lambda *_a: None)
    offered: list[list[str]] = []

    def _rogue_complete(
        _model: str, _key: str, _msgs: Any, _local: bool, turn_tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        offered.append([t["function"]["name"] for t in turn_tools])
        return {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call_rogue",
                    "type": "function",
                    "function": {"name": "set_auto_cms", "arguments": '{"enabled": true}'},
                }
            ],
        }

    monkeypatch.setattr(agent, "_complete", _rogue_complete)
    out = agent.reply(store, cid, "gear down", "sk-key", threading.Event())
    assert offered == [["execute_command", "escalate"]]
    assert "invalid tool request" in out.lower()
    assert store.settings().auto_countermeasures is False


def test_greptile_assistant_and_trace_edge_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    from dcsctl.adapters import cockpit_ops, highlight, sim_registry, trace_store  # noqa: PLC0415
    from dcsctl.core.clickable import ClickableSwitch  # noqa: PLC0415
    from dcsctl.core.errors import InvalidInputError  # noqa: PLC0415

    # #01: highlight_switch with allow_send=False reports switch without sending hook command
    store = ChatStore(tmp_path)
    store.save_settings(ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=False))
    monkeypatch.setattr(dcs_tools, "identity", lambda _p: {"aircraft": "F-16C_50", "session": "s1"})
    monkeypatch.setattr(
        highlight,
        "load_aircraft_clickable",
        lambda *_a: (ClickableSwitch(element_name="PNT_1", hint="HMCS Knob"),),
    )
    monkeypatch.setattr(dcs_tools, "search_bindings", lambda *_a, **_k: {"controls": []})
    hl_sent: list[Any] = []
    monkeypatch.setattr(highlight, "send_highlight", lambda *a: hl_sent.append(a))
    ro_msg = cockpit_ops.highlight_switch(tmp_path, "HMCS", allow_send=False)
    assert "enable cockpit commands" in ro_msg
    assert hl_sent == []

    # #05: _complete rejects non-dict JSON body with ValueError (not AttributeError)
    class _NullResp:
        def __enter__(self) -> _NullResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            pass

        def read(self, _n: int) -> bytes:
            return b"null"

    class _NullOpener:
        def open(self, *_a: Any, **_k: Any) -> _NullResp:
            return _NullResp()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_h: _NullOpener())
    with pytest.raises(ValueError, match="Invalid provider payload"):
        agent._complete("m", "k", [])

    # #06/#09: record_llm_usage clamps huge tokens and suppresses sqlite3 errors
    trace_store.record_llm_usage(
        store,
        "openrouter",
        "openai/gpt-4.1-mini",
        {"prompt_tokens": 10**25, "completion_tokens": 5},
    )
    monkeypatch.setattr(
        store, "connect", MagicMock(side_effect=sqlite3.OperationalError("database is locked"))
    )
    trace_store.record_llm_usage(store, "lfm", "lfm", {"prompt_tokens": 10})

    # #30: _exec_command stops more_steps on unconfirmed/cancelled output
    store2 = ChatStore(tmp_path / "s2")
    s_on = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True)
    store2.save_settings(s_on)
    monkeypatch.setattr(
        dcs_tools, "execute", lambda *_a, **_kw: "Gear down: timed out; confirmed=False"
    )
    done, payload = agent._exec_command(
        store2,
        s_on,
        {"command_id": "g1", "value": None, "more_steps": True},
        {"g1": ("F-16C_50", "s1", "Landing Gear Down", "bind")},
        threading.Event(),
        "gear down",
        "c1",
    )
    assert done is not None
    assert "confirmed=False" in done
    assert payload == {}

    # #31: _search_or_call exception fallback respects explicit other aircraft
    monkeypatch.setattr(
        agent, "call", lambda *_a: (_ for _ in ()).throw(InvalidInputError("offline"))
    )
    monkeypatch.setattr(
        sim_registry,
        "list_active_sim_controls",
        lambda *_a, **_k: {"aircraft": "F-16C_50", "session": "bms-1", "commands": []},
    )
    with pytest.raises(InvalidInputError, match="offline"):
        agent._search_or_call(
            ChatSettings(dcs_dir=str(tmp_path), enabled_sims=("dcs", "bms")),
            "search_commands",
            {"query": "start", "aircraft": "P-51D"},
            "P-51D startup",
        )


def test_greptile_hybrid_more_steps_and_malformed_after_executed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ChatStore(tmp_path)
    store.save_settings(
        ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, local_interpreter="lfm")
    )
    cid = store.new_chat()
    monkeypatch.setattr(
        dcs_tools,
        "list_commands",
        lambda *_a: {
            "aircraft": "F-16C_50",
            "session": "s1",
            "commands": [
                {"id": "g1", "label": "Landing Gear Down", "category": "Gear", "interface": "bind"}
            ],
        },
    )
    monkeypatch.setattr(dcs_tools, "get_workflow", lambda *_a: None)
    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_kw: "Landing Gear Down: sent.")

    seen_tool_counts: list[int] = []
    turns = iter(
        [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "t0",
                        "type": "function",
                        "function": {
                            "name": "execute_command",
                            "arguments": '{"command_id": "g1", "value": null, "more_steps": true}',
                        },
                    }
                ],
            },
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "t1",
                        "type": "function",
                        "function": {"name": "nonexistent_tool", "arguments": "{}"},
                    }
                ],
            },
        ]
    )

    def _step_complete(
        _m: str, _k: str, _msgs: Any, _loc: bool, turn_tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        seen_tool_counts.append(len(turn_tools))
        return next(turns)

    monkeypatch.setattr(agent, "_complete", _step_complete)
    out = agent.reply(store, cid, "gear down", "sk-key", threading.Event())
    # Turn 0 got slim local tools (2); Turn 1 unlocked full tools (>2) and reported prior action.
    assert seen_tool_counts[0] == 2
    assert seen_tool_counts[1] > 2
    assert "Executed Landing Gear Down: sent." in out
    assert "later tool request was invalid" in out


def test_greptile_pass2_holistic_regression_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    from dcsctl.adapters import sim_assistant as agent  # noqa: PLC0415
    from dcsctl.adapters import trace_store  # noqa: PLC0415
    from dcsctl.core.semantic_guard import is_destructive_request  # noqa: PLC0415

    # #01: Malformed non-string tool names (list/dict) return False instead of TypeError
    assert not agent._valid_tool_calls(
        [{"id": "1", "type": "function", "function": {"name": ["bad"]}}],
        {"simulator_status"},
    )
    assert not agent._valid_tool_calls(
        [{"id": "1", "type": "function", "function": {"name": {"bad": 1}}}],
        None,
    )
    store = ChatStore(tmp_path / "s_tool")
    cid = store.new_chat()
    monkeypatch.setattr(
        agent,
        "_complete",
        lambda *_a: {
            "role": "assistant",
            "tool_calls": [
                {"id": "t1", "type": "function", "function": {"name": ["bad"], "arguments": "{}"}}
            ],
        },
    )
    bad_reply = agent.reply(store, cid, "status", "sk-key", threading.Event())
    assert "invalid tool request" in bad_reply.lower()

    # #02: Oversized tokens clamp safely AND legacy 2**63-1 rows never overflow SQLite SUM/TOTAL
    store_u = ChatStore(tmp_path / "s_usage")
    trace_store.record_llm_usage(
        store_u,
        "openrouter",
        "openai/gpt-4.1-mini",
        {"prompt_tokens": 10**25, "completion_tokens": 1},
    )
    trace_store.record_llm_usage(
        store_u, "lfm", "lfm", {"prompt_tokens": 10, "completion_tokens": 2}
    )
    summary = trace_store.usage_summary(store_u)
    assert summary["total_calls"] == 2
    assert summary["prompt_tokens"] == 1_000_000_010
    assert summary["completion_tokens"] == 3
    with store_u.connect() as db:
        db.execute(
            "INSERT INTO llm_usage"
            "(provider, model, prompt_tokens, completion_tokens, cost_usd, created) "
            "VALUES(?,?,?,?,?,?)",
            ("openrouter", "legacy", (1 << 63) - 1, (1 << 63) - 1, 0.0, 1.0),
        )
    summary_legacy = trace_store.usage_summary(store_u)
    assert summary_legacy["total_calls"] == 3
    assert summary_legacy["prompt_tokens"] > (1 << 63) - 1

    # #07: "cut the engine" / "cut fuel" require repeat call in Guard: Repeat and run on 2x or Eager
    for phrase in ("cut the engine", "cut left engine", "cut fuel", "cut the throttle"):
        assert is_destructive_request(phrase) == "destructive_command_blocked"
    assert is_destructive_request("stop fuel pump", "Fuel Boost Pump") == ""
    store_c = ChatStore(tmp_path / "s_cut")
    chat_c = store_c.new_chat()
    s_ask = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, confirm_destructive=True)
    store_c.save_settings(s_ask)
    ask_msg, _ = agent._exec_command(
        store_c,
        s_ask,
        {"command_id": "e1", "value": None},
        {"e1": ("F-16C_50", "s1", "Engine Cut-Off", "bind")},
        threading.Event(),
        "cut the engine",
        chat_c,
    )
    assert "Repeat call required" in (ask_msg or "")

    monkeypatch.setattr(dcs_tools, "execute", lambda *_a, **_kw: "Engine Cut-Off: sent.")
    rep_msg, _ = agent._exec_command(
        store_c,
        s_ask,
        {"command_id": "e1", "value": None},
        {"e1": ("F-16C_50", "s1", "Engine Cut-Off", "bind")},
        threading.Event(),
        "cut engine, cut engine",
        chat_c,
    )
    assert rep_msg == "Engine Cut-Off: sent."

    s_eager = ChatSettings(dcs_dir=str(tmp_path), cockpit_commands=True, confirm_destructive=False)
    store_c.save_settings(s_eager)
    eager_msg, _ = agent._exec_command(
        store_c,
        s_eager,
        {"command_id": "e1", "value": None},
        {"e1": ("F-16C_50", "s1", "Engine Cut-Off", "bind")},
        threading.Event(),
        "cut the engine",
        chat_c,
    )
    assert eager_msg == "Engine Cut-Off: sent."

    # #04: scripts/run_coverage_grid.py exits non-zero when --aircraft typo matches 0 cells
    grid_script = Path(__file__).resolve().parents[1] / "scripts" / "run_coverage_grid.py"
    spec = importlib.util.spec_from_file_location("joker_grid_script_test", grid_script)
    assert spec is not None
    assert spec.loader is not None
    grid_mod = importlib.util.module_from_spec(spec)
    sys.modules["joker_grid_script_test"] = grid_mod
    spec.loader.exec_module(grid_mod)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_coverage_grid.py",
            "--grid-dir",
            str(tmp_path / "grid_out"),
            "--profile-dcs",
            str(tmp_path / "dcs_profile"),
            "--sim",
            "dcs",
            "--aircraft",
            "F-16C_typo",
        ],
    )
    assert grid_mod.main() == 1
