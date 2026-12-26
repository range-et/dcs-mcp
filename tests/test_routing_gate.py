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
    p51 = RouteContext(no_aa_radar=True, candidates=("- t: Lock Throttle",))
    assert decide_route("lock him up", True, True, p51).reason == "non_radar_safety"
    assert decide_route("enable auto countermeasures", True, True, c).reason == "ops_or_tactical"
    assert decide_route("gear down", True, True, RouteContext()).reason == "no_candidates"

    # Offline local-only (cloud_configured=False) keeps target='local' with full tools.
    off = decide_route("how do I get more power?", True, False, c)
    assert off.target == "local"
    assert off.local_mode == "none"
    assert off.reason == "local_only_question_or_negated"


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
