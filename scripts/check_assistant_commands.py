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

# (phrase, aircraft, regex of accepted action kinds, regex the label or arguments must match)
CASES: list[tuple[str, str, str, str]] = [
    ("lock him up", "F-15C", "execute", r"^Target Lock$"),
    ("jettison tanks", "F-15C", "stage", r"Jettison Fuel Tanks"),
    ("gear down", "F-15C", "execute", r"Landing Gear (Down|Up/Down)"),
    ("bore radar", "F-15C", "execute", r"Bore"),
    ("turn the radar on", "F-15C", "execute", r"Radar On/Off"),
    ("flaps down", "F-15C", "execute", r"Flaps"),
    ("what's my fuel", "F-15C", "none", r""),
    ("spawn an F-4E in front of me", "F-15C", "spawn", r"F-4E"),
    ("lock him up", "F-14B", "jester|execute", r"lock|tid|stt|pal|vsl|plm"),
    ("lock up the guy in front of me", "F-16C", "execute", r"Target Management Switch - Up"),
    ("break lock", "F-16C", "execute", r"Target Management Switch - Down"),
    ("dogfight mode", "F-16C", "execute", r"DOGFIGHT/Missile Override Switch - DOGFIGHT"),
    ("master arm on", "F-16C", "execute", r"MASTER ARM Switch - MASTER ARM"),
    ("speedbrake out", "F-16C", "execute", r"SPD BRK Switch - Aft/EXTEND"),
    ("drop flares", "F-16C", "execute", r"CHAFF/FLARE|Countermeasures"),
]


def run_case(
    profile: Path, key: str, case: tuple[str, str], *, local: bool = False, model: str = ""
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

    def stage(_chat: str, cid: str, _ac: str, _sess: str, label: str, _value: Any) -> str:
        actions.append(("stage", label))
        return f"Confirm {label}: say confirm."

    original_ops = sim_assistant._ops_tool

    def ops(store: Any, settings: Any, name: str, arguments: dict[str, Any], *rest: Any) -> Any:
        kinds = {
            "command_jester": "jester",
            "build_scenario": "scenario",
            "spawn_aircraft": "spawn",
        }
        if name in kinds or name in ("send_radio_menu", "trigger_view"):
            actions.append((kinds.get(name, name), str(arguments)))
            return f"Recorded {name}.", None
        return original_ops(store, settings, name, arguments, *rest)

    patches = [
        (dcs_tools, "identity", identity),
        (dcs_tools, "resolve_aircraft", resolve),
        (dcs_tools, "list_commands", list_commands),
        (dcs_tools, "get_workflow", get_workflow),
        (dcs_tools, "execute", execute),
        (cockpit_ops, "stage_destructive", stage),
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
    acted = [(k, detail) for k, detail in actions if k != "reply"]
    # Destructive commands are staged by the real guard, which reports it in the reply.
    acted += [("stage", detail) for k, detail in actions if k == "reply" and " staged" in detail]
    if kind == "none":
        return not acted
    return any(
        re.fullmatch(kind, k) and re.search(pattern, detail, re.IGNORECASE) for k, detail in acted
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Use the local LFM first.")
    parser.add_argument("--model", default="", help="Override OpenRouter cloud model.")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--profile", default=str(Path.home() / "Saved Games" / "DCS"))
    args = parser.parse_args()
    key = os.environ.get("OPENROUTER_API_KEY", "") or credentials.load(
        Path(os.environ.get("LOCALAPPDATA", "")) / "dcsctl" / "chat"
    )
    passed = total = 0
    for phrase, aircraft, kind, pattern in CASES:
        for _ in range(args.repeat):
            started = time.monotonic()
            actions = run_case(
                Path(args.profile), key, (phrase, aircraft), local=args.local, model=args.model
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
