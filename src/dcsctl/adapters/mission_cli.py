# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless access to the same mission tools and model runner used by Joker."""

import argparse
import json
from pathlib import Path
from typing import Any

from dcsctl.adapters import mission_agent, mission_tools
from dcsctl.adapters.chat_store import ChatStore, default_home
from dcsctl.core.mission import AgentLimits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="joker2 mission")
    parser.add_argument("--home", type=Path, default=default_home())
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("tools")
    call = commands.add_parser("call")
    call.add_argument("tool", choices=mission_tools.TOOLS)
    call.add_argument("--arguments", default="{}", help="JSON object")
    call.add_argument("--file", type=Path, help="Read JSON arguments from UTF-8 file")
    run = commands.add_parser("run")
    run.add_argument("--instructions", type=Path, required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--max-steps", type=int, default=250)
    run.add_argument("--max-seconds", type=float, default=1800)
    run.add_argument("--max-response-tokens", type=int, default=4096)
    run.add_argument("--reasoning-effort", choices=("none", "low", "medium", "high"))
    args = parser.parse_args(argv)
    store = ChatStore(args.home)
    result: Any
    if args.operation == "tools":
        result = mission_tools.schemas()
    elif args.operation == "call":
        raw = args.file.read_text(encoding="utf-8-sig") if args.file else args.arguments
        result = mission_tools.MissionTools(store).call(args.tool, json.loads(raw))
    else:
        result = mission_agent.run(
            store,
            args.instructions.read_text(encoding="utf-8-sig"),
            args.model,
            args.output,
            AgentLimits(
                max_steps=args.max_steps,
                max_seconds=args.max_seconds,
                max_response_tokens=args.max_response_tokens,
                reasoning_effort=args.reasoning_effort,
            ),
        )
    print(json.dumps(result, ensure_ascii=True))
    return (
        1
        if isinstance(result, dict)
        and result.get("outcome") in ("failed", "blocked", "limit_reached")
        else 0
    )


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
