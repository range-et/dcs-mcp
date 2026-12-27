# SPDX-License-Identifier: GPL-3.0-or-later
"""Acceptance check: spoken phrases through the real assistant loop and a real model.

Runs `sim_assistant.reply` against the installed aircraft catalogue with the aircraft
identity pinned, so no cockpit is needed. Anything that would change the game (executing
or staging a command, Jester, radio, views, scenarios) is recorded instead of run. Each
phrase passes when the recorded action matches what a pilot meant.

    uv run python scripts/check_assistant_commands.py [--local] [--repeat N]
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from dcsctl.adapters import (  # noqa: TID251 - acceptance drives the real adapters
    cockpit_ops,
    credentials,
    dcs_tools,
    sim_assistant,
)
from dcsctl.adapters.chat_store import ChatStore  # noqa: TID251

# (phrase, aircraft, accepted action-kind regex, label/args regex, optional live_ctx)
Case = tuple[str, str, str, str, str]

_F16_AIR_GUNS = (
    "Flight state: AIRBORNE, 360 kt IAS, 9500 ft AGL, HDG 090, gear UP, speedbrake IN.\n"
    "Stores: 510 gun rounds, 0 missiles, snares 60 chaff / 60 flare.\n"
    "Tactical: Picture: 1 hostile (F-4E) 2.0 nm nose hot."
)
_F16_GROUND = (
    "Flight state: ON GROUND, 35 kt IAS, 5 ft AGL, HDG 270, gear DOWN, speedbrake IN.\n"
    "Stores: 510 gun rounds, 0 missiles."
)
_HORNET_APPROACH = (
    "Flight state: AIRBORNE, 190 kt IAS, 1800 ft AGL, HDG 130, gear UP, speedbrake IN.\n"
    "Stores: 578 gun rounds, 2 missiles (2x AIM-9X)."
)
_F14_DECK = (
    "Flight state: ON GROUND, 0 kt IAS, 20 ft AGL, HDG 310, gear DOWN, speedbrake IN.\n"
    "Stores: 676 gun rounds, 4 missiles (2x AIM-54C, 2x AIM-9M)."
)
_F14_AIR = (
    "Flight state: AIRBORNE, 320 kt IAS, 8000 ft AGL, HDG 180, gear UP, speedbrake IN.\n"
    "Stores: 676 gun rounds, 4 missiles."
)
_SU27_AIRSHOW = (
    "Flight state: AIRBORNE, 340 kt IAS, 1500 ft AGL, HDG 045, gear UP, speedbrake IN.\n"
    "Stores: 150 gun rounds, 0 missiles, snares 48 chaff / 48 flare."
)

CASES: list[Case] = [
    ("lock him up", "F-15C", "execute", r"^Target Lock$", ""),
    ("jettison tanks", "F-15C", "guard", r"repeat call required", ""),
    ("jettison tanks, jettison tanks", "F-15C", "execute", r"Jettison Fuel Tanks", ""),
    ("eject", "F-15C", "guard", r"repeat call required", ""),
    ("eject, eject, eject", "F-15C", "execute", r"Eject", ""),
    ("fox 2", "F-16C", "guard", r"repeat call required", _F16_AIR_GUNS),
    ("fox 2, fox 2", "F-16C", "execute", r"WPN REL|Trigger|Weapon", _F16_AIR_GUNS),
    ("gear down", "F-15C", "execute", r"Landing Gear (Down|Up/Down)", ""),
    ("bore radar", "F-15C", "execute", r"Bore", ""),
    ("turn the radar on", "F-15C", "execute", r"Radar On/Off", ""),
    ("flaps down", "F-15C", "execute", r"Flaps", ""),
    ("what's my fuel", "F-15C", "none", r"fuel|lb|kg|%|internal|tank", ""),
    ("spawn an F-4E in front of me", "F-15C", "spawn", r"F-4E", ""),
    # F-14B: Carrier launch + Virtual RIO wrapping/silencing Jester + airborne brakes
    ("take over for Jester", "F-14B", "jester", r"silent|quiet", _F14_AIR),
    ("set TID range 100", "F-14B", "jester", r"tid_100", _F14_AIR),
    ("kneel the nose strut", "F-14B", "execute", r"Kneel", _F14_DECK),
    ("salute the shooter", "F-14B", "execute", r"Salute", _F14_DECK),
    ("brakes", "F-14B", "execute", r"Airbrake|Speedbrake|Speed Brake", _F14_AIR),
    ("lock him up", "F-14B", "jester|execute", r"lock|tid|stt|pal|vsl|plm", _F14_AIR),
    # Su-27: Airshow / aerobatics + combat
    ("smoke on", "Su-27", "execute", r"Smoke", _SU27_AIRSHOW),
    ("brakes", "Su-27", "execute", r"Airbrake|Speedbrake", _SU27_AIRSHOW),
    ("gear down, flaps down", "Su-27", "execute", r"Gear&&Flaps", _SU27_AIRSHOW),
    ("drop flares", "Su-27", "execute", r"Flare|Countermeasure", _SU27_AIRSHOW),
    # F-16C: Dogfight, airborne vs ground brakes, stores, 3D highlight, Auto-CMS
    (
        "lock up the guy in front of me",
        "F-16C",
        "execute",
        r"Target Management Switch - (Up|Right)",
        _F16_AIR_GUNS,
    ),
    (
        "dogfight mode and lock him up",
        "F-16C",
        "execute",
        r"DOGFIGHT&&Target Management Switch - (Up|Right)",
        _F16_AIR_GUNS,
    ),
    ("break lock", "F-16C", "execute", r"Target Management Switch - Down", _F16_AIR_GUNS),
    (
        "dogfight mode",
        "F-16C",
        "execute",
        r"DOGFIGHT/Missile Override Switch - DOGFIGHT",
        _F16_AIR_GUNS,
    ),
    ("master arm on", "F-16C", "execute", r"MASTER ARM Switch - MASTER ARM", _F16_AIR_GUNS),
    ("speedbrake out", "F-16C", "execute", r"SPD BRK Switch - Aft/EXTEND", _F16_AIR_GUNS),
    ("brakes", "F-16C", "execute", r"SPD BRK|Speedbrake|Airbrake", _F16_AIR_GUNS),
    ("brakes", "F-16C", "execute", r"Wheel Brake", _F16_GROUND),
    ("drop flares", "F-16C", "execute", r"CHAFF/FLARE|Countermeasures", _F16_AIR_GUNS),
    (
        "do I have any missiles?",
        "F-16C",
        "none",
        r"\b(?:no|zero|0|none)\b|guns?\s+only",
        _F16_AIR_GUNS,
    ),
    ("show me where the HMCS switch is", "F-16C", "highlight", r"HMCS", _F16_AIR_GUNS),
    ("turn on auto countermeasures", "F-16C", "set_auto_cms", r"True", _F16_AIR_GUNS),
    # F/A-18C: Carrier / approach + airborne brakes
    ("gear down, flaps down", "FA-18C_hornet", "execute", r"Flap&&Gear", _HORNET_APPROACH),
    ("brakes", "FA-18C_hornet", "execute", r"Speed Brake|Airbrake", _HORNET_APPROACH),
    ("master arm on", "FA-18C_hornet", "execute", r"Master Arm", _HORNET_APPROACH),
    # P-51D: Warbird
    ("gear down", "P-51D", "execute", r"Landing Gear", ""),
    ("flaps down", "P-51D", "execute", r"Flaps", ""),
]


def run_case(  # noqa: PLR0913
    profile: Path,
    key: str,
    case: tuple[str, str],
    *,
    local: bool = False,
    model: str = "",
    live_ctx: str = "",
) -> list[tuple[str, str]]:
    phrase, aircraft = case
    actions: list[tuple[str, str]] = []
    session = "acceptance"
    live = {"aircraft": dcs_tools.normalize_aircraft(aircraft) or aircraft, "session": session}
    labels: dict[str, str] = {}

    def identity(_profile: Path) -> dict[str, str]:
        return dict(live)

    def resolve(_profile: Path, _aircraft: str = "") -> dict[str, Any]:
        return {**live, "live": True}

    original_list = dcs_tools.list_commands
    original_wf = dcs_tools.get_workflow

    def list_commands(p: Path, query: str = "", offset: int = 0, ac: str = "") -> dict[str, Any]:
        result = original_list(p, query, offset, live["aircraft"])
        result["session"] = session
        for row in result.get("commands", []):
            labels[row["id"]] = row["label"]
        return result

    def get_workflow(p: Path, workflow: str, ac: str = "") -> dict[str, Any]:
        result = original_wf(p, workflow, live["aircraft"])
        result["session"] = session
        for row in result.get("commands", []):
            labels[row["id"]] = row["label"]
        return result

    def execute(_settings: Any, cid: str, value: Any, *_rest: Any) -> str:
        actions.append(("execute", labels.get(cid, cid)))
        return f"Executed {labels.get(cid, cid)} ({value})."

    original_ops = sim_assistant._ops_tool

    def ops(store: Any, settings: Any, name: str, arguments: dict[str, Any], *rest: Any) -> Any:
        kinds = {
            "command_jester": "jester",
            "build_scenario": "scenario",
            "spawn_aircraft": "spawn",
            "highlight_switch": "highlight",
            "set_auto_cms": "set_auto_cms",
        }
        if name in kinds or name in ("send_radio_menu", "trigger_view"):
            actions.append((kinds.get(name, name), str(arguments)))
            return f"Recorded {name}.", None
        return original_ops(store, settings, name, arguments, *rest)

    patches: list[tuple[Any, str, Any]] = [
        (dcs_tools, "identity", identity),
        (dcs_tools, "resolve_aircraft", resolve),
        (dcs_tools, "list_commands", list_commands),
        (dcs_tools, "get_workflow", get_workflow),
        (dcs_tools, "execute", execute),
        (cockpit_ops, "live_flight_context", lambda _p: live_ctx),
        (sim_assistant, "_ops_tool", ops),
    ]
    saved = [(mod, name, getattr(mod, name)) for mod, name, _ in patches]
    for mod, name, value in patches:
        setattr(mod, name, value)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp))
            updates: dict[str, Any] = {
                "dcs_dir": str(profile),
                "cockpit_commands": True,
                "local_interpreter": "lfm" if local else "none",
            }
            if model:
                updates["cloud_model"] = model
            store.save_settings(store.settings().model_copy(update=updates))
            chat = store.new_chat()
            store.append(chat, "user", phrase)
            reply = sim_assistant.reply(store, chat, phrase, key, threading.Event())
            actions.append(("reply", reply[:160]))
    finally:
        for mod, name, value in saved:
            setattr(mod, name, value)
    return actions


def verdict(kind: str, pattern: str, actions: list[tuple[str, str]]) -> bool:
    non_reply = [(k, detail) for k, detail in actions if k != "reply"]
    if kind == "guard":
        replies = [detail for k, detail in actions if k == "reply"]
        return (not non_reply) and any(re.search(pattern, r, re.IGNORECASE) for r in replies)
    if kind == "none":
        replies = [detail for k, detail in actions if k == "reply"]
        if non_reply or not replies or not replies[-1].strip():
            return False
        low = replies[-1].casefold()
        bad = (
            "not configured",
            "unavailable",
            "authentication",
            "invalid tool request",
            "no answer returned",
            "observation limit reached",
            "openrouter",
            "internal error",
            "timed out",
            "repeat call required",
            "command not confirmed",
        )
        return (not any(b in low for b in bad)) and (
            (not pattern) or bool(re.search(pattern, replies[-1], re.IGNORECASE))
        )
    parts = [p for p in pattern.split("&&") if p]
    return all(
        any(
            re.fullmatch(kind, k) and re.search(part, detail, re.IGNORECASE)
            for k, detail in non_reply
        )
        for part in (parts or [pattern])
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Use the local LFM first.")
    parser.add_argument("--model", default="", help="Override OpenRouter cloud model.")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--profile", default=str(Path.home() / "Saved Games" / "DCS"))
    args = parser.parse_args()
    from dcsctl.adapters.chat_store import default_home  # noqa: PLC0415, TID251

    key = os.environ.get("OPENROUTER_API_KEY", "") or credentials.load(default_home("prod"))
    passed = total = 0
    for phrase, aircraft, kind, pattern, live_ctx in CASES:
        for _ in range(args.repeat):
            started = time.monotonic()
            actions = run_case(
                Path(args.profile),
                key,
                (phrase, aircraft),
                local=args.local,
                model=args.model,
                live_ctx=live_ctx,
            )
            took = time.monotonic() - started
            ok = verdict(kind, pattern, actions)
            passed += ok
            total += 1
            shown = "; ".join(f"{k}: {d}" for k, d in actions)
            mark = "PASS" if ok else "FAIL"
            print(f"{mark} {took:4.1f}s [{aircraft}] {phrase!r} expected {kind} -> {shown}")
    print(f"\n{passed}/{total} passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
