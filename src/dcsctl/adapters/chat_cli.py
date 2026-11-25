# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop launcher and JSON commands for a supervising assistant."""

import argparse
import json
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path

from dcsctl.adapters import catalog_actions, dcs_runtime, hook_install, native_commands
from dcsctl.adapters.chat_store import ChatStore, default_home
from dcsctl.core.errors import DcsctlError


def _export_commands(dcs_dir: Path, aircraft: str, destination: Path | None) -> None:
    payload = (
        {
            "aircraft": aircraft,
            "provider": "native-dcs-input",
            "controls": [asdict(c) for c in native_commands.catalogue(dcs_dir, aircraft)],
        }
        if aircraft in native_commands.FC3
        else catalog_actions.catalogue(dcs_dir, aircraft)
    )
    if aircraft in native_commands.F14:
        payload["jester"] = [asdict(c) for c in native_commands.jester_catalogue(aircraft)]
    if aircraft in catalog_actions.AIRCRAFT:
        try:
            payload["native_controls"] = [
                asdict(c) for c in native_commands.catalogue(dcs_dir, aircraft)
            ]
        except (DcsctlError, OSError) as exc:
            payload["native_unavailable"] = str(exc)
    output = json.dumps(payload, ensure_ascii=True, indent=2)
    if destination:
        destination.write_text(output, encoding="utf-8")
        print(json.dumps({"written": str(destination)}))
    else:
        print(output)


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0912 - command entry dispatch
    supplied = list(sys.argv[1:] if argv is None else argv)
    if supplied and supplied[0] == "mission":
        from dcsctl.adapters.mission_cli import main as mission_main  # noqa: PLC0415

        return mission_main(supplied[1:])
    parser = argparse.ArgumentParser(prog="joker2", description="Joker 2 companion for DCS World")
    parser.add_argument(
        "--home", type=Path, default=default_home(), help="local chat data directory"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("mission", help="mission tools and OpenRouter agent; use mission --help")
    gui = commands.add_parser("open", help="open the desktop chat window")
    gui.add_argument("--dcs-dir", type=Path, help="Saved Games DCS profile for native chat")
    for name in ("native-install", "native-uninstall"):
        native = commands.add_parser(name, help="change native chat hook while DCS is closed")
        native.add_argument("--dcs-dir", type=Path, required=True)
    commands.add_parser("pending", help="list pending supervised requests with context as JSON")
    catalog = commands.add_parser(
        "commands", help="export the installed aircraft command catalogue"
    )
    catalog.add_argument("--dcs-dir", type=Path, required=True)
    catalog.add_argument("--aircraft", required=True)
    catalog.add_argument("--output", type=Path, help="save complete JSON catalogue locally")
    reply = commands.add_parser("reply", help="answer one exact pending request")
    reply.add_argument("id")
    reply.add_argument("--file", type=Path, required=True, help="UTF-8 reply text file (max 32 KB)")
    args = parser.parse_args(argv)
    try:
        store = ChatStore(args.home)
        if args.command == "open":
            from dcsctl.adapters.chat_ui import launch  # noqa: PLC0415 - Tk optional for relay CLI

            launch(store, args.dcs_dir)
        elif args.command in ("native-install", "native-uninstall"):
            if sys.platform == "win32":
                if dcs_runtime.running_dcs():
                    raise ValueError("Close DCS before changing hooks.")
                if not args.dcs_dir.is_dir():
                    raise ValueError("DCS profile must be an existing directory.")
                source = (
                    files("dcsctl").joinpath("lua/dcsctl-chat-hook.lua").read_bytes()
                    if args.command == "native-install"
                    else None
                )
                print(json.dumps(hook_install.change(args.dcs_dir, source, kind="chat")))
            else:
                raise ValueError("Native hook installation is supported on Windows only.")
        elif args.command == "commands":
            _export_commands(args.dcs_dir, args.aircraft, args.output)
        elif args.command == "pending":
            print(json.dumps(store.pending(), ensure_ascii=True))
        else:  # argparse restricts the remaining command to reply.
            with args.file.open("rb") as source:
                data = source.read(32001)
            if len(data) > 32000:
                raise ValueError("Reply file exceeds 32 KB.")
            store.reply(args.id, data.decode("utf-8-sig"))
            print(json.dumps({"id": args.id, "status": "ready"}))
    except (ValueError, OSError, sqlite3.Error, DcsctlError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
