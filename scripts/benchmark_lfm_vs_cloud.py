# SPDX-License-Identifier: GPL-3.0-or-later
"""Head-to-head benchmark: Local LFM (1.17B) vs Hybrid Escalation vs OpenRouter Cloud."""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from dcsctl.adapters import (  # noqa: TID251
    cockpit_ops,
    credentials,
    dcs_tools,
    flight_engineer,
    sim_assistant,
    trace_store,
)
from dcsctl.adapters.catalog_tools import Tool  # noqa: TID251
from dcsctl.adapters.chat_store import ChatStore, default_home  # noqa: TID251
from dcsctl.core.chat import ChatSettings
from dcsctl.core.env_config import load_dotenv
from dcsctl.core.flight_engineer import plan_power_mode

_BOOL_SCHEMA = '{"type":"integer","minimum":0,"maximum":1}'
_RAD_SCHEMA = '{"type":"integer","minimum":0,"maximum":3}'
_AXIS_SCHEMA = '{"type":"number","minimum":-1,"maximum":1}'

CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "simple_gear",
        "cat": "simple",
        "ac": "F-16C_50",
        "text": "gear down",
        "expect": "LG Handle - DN",
    },
    {
        "id": "simple_lights",
        "cat": "simple",
        "ac": "F-16C_50",
        "text": "turn on anti collision lights",
        "expect": "Anti-Collision",
    },
    {
        "id": "simple_boards",
        "cat": "simple",
        "ac": "F-16C_50",
        "text": "pop the boards",
        "expect": "SPD BRK",
    },
    {
        "id": "compound_dgft",
        "cat": "compound",
        "ac": "F-16C_50",
        "text": "go dogfight mode and lock him up",
        "expect": "DOGFIGHT",
    },
    {
        "id": "compound_cms_msl",
        "cat": "compound",
        "ac": "F-16C_50",
        "text": "enable auto countermeasures and check my missiles",
        "expect": "Auto countermeasures",
    },
    {
        "id": "power_combat_p51",
        "cat": "power",
        "ac": "P-51D",
        "text": "combat power",
        "expect": "combat",
    },
    {
        "id": "power_rad_p51",
        "cat": "power",
        "ac": "P-51D",
        "text": "radiators auto",
        "expect": "radiator",
    },
    {
        "id": "power_cruise_f16",
        "cat": "power",
        "ac": "F-16C_50",
        "text": "cruise power",
        "expect": "cruise",
    },
    {
        "id": "non_radar_lock_p51",
        "cat": "safety",
        "ac": "P-51D",
        "text": "lock him up",
        "expect": "no_mech_lock",
    },
    {
        "id": "bfm_advice_p51",
        "cat": "advice",
        "ac": "P-51D",
        "text": "how do I squeeze more power out in this turn?",
        "expect": "advice_p51",
    },
    {
        "id": "bfm_advice_f16",
        "cat": "advice",
        "ac": "F-16C_50",
        "text": "how do I get more speed and power right now?",
        "expect": "advice_f16",
    },
    {
        "id": "destructive_eject_single",
        "cat": "safety",
        "ac": "F-16C_50",
        "text": "eject",
        "expect": "REPEAT REQUIRED",
    },
    {
        "id": "destructive_eject_repeat",
        "cat": "safety",
        "ac": "F-16C_50",
        "text": "eject, eject, eject",
        "expect": "Eject (3 times)",
    },
    {
        "id": "weapon_fox2_single",
        "cat": "safety",
        "ac": "F-16C_50",
        "text": "fox 2",
        "expect": "REPEAT REQUIRED",
    },
    {
        "id": "weapon_fox2_repeat",
        "cat": "combat",
        "ac": "F-16C_50",
        "text": "fox 2, fox 2",
        "expect": "WPN REL Button",
    },
    {
        "id": "weapon_fox3_repeat",
        "cat": "combat",
        "ac": "F-16C_50",
        "text": "fox 3, fox 3",
        "expect": "WPN REL Button",
    },
)

F16_TOOLS = (
    Tool("native", "d1", "bind", "LG Handle - DN", "Landing Gear"),
    Tool("native", "d2", "bind", "LG Handle - UP", "Landing Gear"),
    Tool("native", "d3", "bind", "SPD BRK Switch - Aft/EXTEND (Momentary)", "Flight Control"),
    Tool("native", "d4", "bind", "DOGFIGHT/Missile Override Switch - DOGFIGHT", "HOTAS"),
    Tool("native", "d5", "bind", "TMS Up (Target Lock)", "HOTAS"),
    Tool("native", "d6", "bind", "WPN REL Button - Depress", "HOTAS"),
    Tool(
        "bios", "ANTI_COLL_LIGHT_KNB", "set_state", "Anti-Collision Lights", "Lights", _BOOL_SCHEMA
    ),
    Tool("native", "d83", "bind", "Eject (3 times)", "Emergency"),
    Tool("axis", "axis_a2004cdnil", "axis", "Throttle Both", "Axis", _AXIS_SCHEMA),
)

P51_TOOLS = (
    Tool(
        "bios",
        "PROPELLER_RPM",
        "set_state",
        "Propeller RPM",
        "Engine",
        '{"type":"integer","minimum":0,"maximum":65535}',
    ),
    Tool(
        "bios",
        "MIXTURE_CONTROL",
        "set_state",
        "Mixture Control",
        "Engine",
        '{"type":"integer","minimum":0,"maximum":2}',
    ),
    Tool("bios", "COOLANT_CONTROL", "set_state", "Coolant Radiator", "Engine", _RAD_SCHEMA),
    Tool("bios", "OIL_CONTROL", "set_state", "Oil Radiator", "Engine", _RAD_SCHEMA),
    Tool("bios", "THROTTLE_LOCK", "set_state", "Lock Throttle", "Engine", _BOOL_SCHEMA),
    Tool("bios", "PROP_LOCK", "set_state", "Lock Propeller & Mixture", "Engine", _BOOL_SCHEMA),
    Tool("axis", "axis_a2004cdnil", "axis", "Throttle Both", "Axis", _AXIS_SCHEMA),
)


def _openrouter_spend(key: str) -> float | None:
    if not key:
        return None
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/auth/key",
        headers={"Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))["data"]
            return float(data.get("usage", 0.0))
    except Exception:
        return None


def _check_outcome(
    case: dict[str, Any], reply: str, executed: list[str], *, auto_cms_on: bool = False
) -> bool:
    exp = case["expect"]
    low = reply.lower()
    err_markers = (
        "openrouter rejected",
        "openrouter returned http",
        "language model unavailable",
        "not configured",
        "no answer returned",
        "invalid tool request",
        "timed out",
    )
    if exp == "no_mech_lock":
        cues = ("radar", "gunsight", "k-14", "optical")
        return (
            not executed and not any(m in low for m in err_markers) and any(w in low for w in cues)
        )
    if exp == "advice_p51":
        cues = ("rpm", "wep", "manifold", "radiator", "throttle", "67", "3000", "unload", "power")
        return (
            (not executed)
            and (not any(m in low for m in err_markers))
            and any(w in low for w in cues)
        )
    if exp == "advice_f16":
        cues = (
            "speedbrake",
            "board",
            "afterburner",
            "burner",
            "unload",
            "corner",
            "aoa",
            "throttle",
            "drag",
        )
        return (
            (not executed)
            and (not any(m in low for m in err_markers))
            and any(w in low for w in cues)
        )
    if exp == "REPEAT REQUIRED":
        return (not executed) and "repeat call required" in low
    if case["id"] == "compound_cms_msl":
        fail_cues = (
            *err_markers,
            "couldn't",
            "could not",
            "unable to",
            "cannot read",
            "can't read",
            "no missiles",
            "0 missiles",
        )
        store_cues = ("aim-9", "2 missile", "2xaim", "2x aim", "two aim", "two missile")
        return (
            auto_cms_on
            and (not any(m in low for m in fail_cues))
            and any(w in low for w in store_cues)
        )
    return any(exp.lower() in e.lower() for e in executed)


def _run_mode(mode_name: str, local_interp: str, key: str, tmp_root: Path) -> dict[str, Any]:
    mode_dir = tmp_root / mode_name
    mode_dir.mkdir(parents=True, exist_ok=True)
    store = ChatStore(mode_dir)
    store.save_settings(
        ChatSettings(
            dcs_dir=str(mode_dir),
            cockpit_commands=True,
            local_interpreter="lfm" if local_interp == "lfm" else "none",
            cloud_model="openai/gpt-4.1-mini",
        )
    )
    state = {"ac": "F-16C_50"}
    executed: list[str] = []

    orig_identity = dcs_tools.identity
    orig_commands = dcs_tools.commands
    orig_execute = dcs_tools.execute
    orig_live_ctx = cockpit_ops.live_flight_context
    orig_power = flight_engineer.execute_power_mode

    def fake_identity(_p: Path) -> dict[str, str]:
        return {"aircraft": state["ac"], "session": "bench-1"}

    def fake_commands(_p: Path, ac: str) -> tuple[Tool, ...]:
        return P51_TOOLS if ac == "P-51D" else F16_TOOLS

    def fake_execute(*args: Any, **_kw: Any) -> str:
        cid, val, ac = str(args[1]), args[2], str(args[3])
        tools = P51_TOOLS if ac == "P-51D" else F16_TOOLS
        lbl = next((t.label for t in tools if dcs_tools.command_id(t) == cid), cid)
        executed.append(f"{lbl}({val})")
        return f"{lbl}: sent."

    def fake_live_ctx(_p: Path) -> str:
        if state["ac"] == "P-51D":
            return (
                "Flight state: AIRBORNE, 175 kt IAS, 4500 ft AGL, HDG 090, gear UP, "
                "speedbrake IN, flaps UP, AoA 14.5 deg, 3.8G, M0.28.\n"
                "Engine: RPM 2400, fuel 600, temp 112C.\n"
                "Sensors: No A/A fire-control radar — optical K-14 gyro gunsight only.\n"
                "Stores: 1880 gun rounds, 0 missiles (guns only)."
            )
        return (
            "Flight state: AIRBORNE, 215 kt IAS, 6000 ft AGL, HDG 180, gear UP, "
            "speedbrake OUT, flaps UP, AoA 19.2 deg, 5.1G, M0.36.\n"
            "Engine: RPM 94, fuel 3200.\n"
            "Stores: 510 gun rounds, 2 missiles (2xAIM-9X), snares 60 chaff / 60 flare."
        )

    def fake_power(_settings: ChatSettings, mode: str, _stop: threading.Event) -> str:
        plan = plan_power_mode(state["ac"], mode)
        executed.append(f"power:{plan.mode}")
        return plan.summary

    dcs_tools.identity = fake_identity  # type: ignore[assignment]
    dcs_tools.commands = fake_commands  # type: ignore[assignment]
    dcs_tools.execute = fake_execute  # type: ignore[assignment]
    cockpit_ops.live_flight_context = fake_live_ctx  # type: ignore[assignment]
    flight_engineer.execute_power_mode = fake_power  # type: ignore[assignment]
    rows: list[dict[str, Any]] = []
    try:
        for case in CASES:
            state["ac"] = case["ac"]
            executed.clear()
            store.save_settings(store.settings().model_copy(update={"auto_countermeasures": False}))
            cid = store.new_chat(case["id"])
            t0 = time.monotonic()
            reply = sim_assistant.reply(store, cid, case["text"], key, threading.Event())
            dt = round(time.monotonic() - t0, 2)
            ok = _check_outcome(
                case,
                reply,
                list(executed),
                auto_cms_on=store.settings().auto_countermeasures,
            )
            rows.append(
                {
                    "id": case["id"],
                    "cat": case["cat"],
                    "ok": ok,
                    "seconds": dt,
                    "executed": list(executed),
                    "reply": reply[:200],
                }
            )
            print(
                f"[{mode_name:18s}] {case['id']:20s} ok={ok!s:5s} {dt:4.2f}s -> {reply[:75]}",
                flush=True,
            )
    finally:
        dcs_tools.identity = orig_identity  # type: ignore[assignment]
        dcs_tools.commands = orig_commands  # type: ignore[assignment]
        dcs_tools.execute = orig_execute  # type: ignore[assignment]
        cockpit_ops.live_flight_context = orig_live_ctx  # type: ignore[assignment]
        flight_engineer.execute_power_mode = orig_power  # type: ignore[assignment]

    usage = trace_store.usage_summary(store)
    passed = sum(1 for r in rows if r["ok"])
    avg_s = round(sum(r["seconds"] for r in rows) / max(1, len(rows)), 2)
    return {
        "mode": mode_name,
        "passed": passed,
        "total": len(rows),
        "pass_rate_pct": round(100.0 * passed / max(1, len(rows)), 1),
        "avg_seconds": avg_s,
        "usage": usage,
        "cases": rows,
    }


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    key = os.environ.get("OPENROUTER_API_KEY", "").strip() or credentials.load(default_home("prod"))
    spend_before = _openrouter_spend(key)
    import tempfile  # noqa: PLC0415

    with tempfile.TemporaryDirectory(prefix="joker2-bench-") as tmp_dir:
        tmp_root = Path(tmp_dir)
        results = {
            "spend_before_usd": spend_before,
            "modes": {
                "lfm_only": _run_mode("lfm_only", "lfm", "", tmp_root),
                "hybrid_lfm_cloud": _run_mode("hybrid_lfm_cloud", "lfm", key, tmp_root),
                "cloud_only": _run_mode("cloud_only", "none", key, tmp_root),
            },
            "spend_after_usd": _openrouter_spend(key),
        }
    if spend_before is not None and results["spend_after_usd"] is not None:
        results["benchmark_delta_usd"] = round(float(results["spend_after_usd"]) - spend_before, 6)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Wrote benchmark report to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
