# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop launcher and JSON commands for a supervising assistant."""

import argparse
import json
import os
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path

from dcsctl.adapters import (
    catalog_actions,
    credentials,
    dcs_runtime,
    dcs_tools,
    hook_install,
    launcher,
    native_commands,
    version_check,
)
from dcsctl.adapters.chat_store import ChatStore, default_home, read_settings
from dcsctl.core.env_config import load_dotenv
from dcsctl.core.errors import DcsctlError
from dcsctl.core.version_check import DEFAULT_TIMEOUT_SECONDS, JOKER_MASTER_VERSION_URL


def _run_version_check(args: argparse.Namespace) -> int:
    try:
        result = version_check.check_updates(
            local_version=args.local_version,
            local_manifest=args.local_manifest,
            manifest_url=args.manifest_url,
            skip_remote=args.skip_remote,
            timeout=args.timeout,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"VERSION CHECK ERROR: {exc}", file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps(result.model_dump(), ensure_ascii=True, indent=2))
    else:
        print(result.message)
    if result.status == "up_to_date":
        return 0
    if result.status == "offline" and not args.strict:
        return 0
    return 1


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


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0912, PLR0915 - command entry dispatch
    load_dotenv()
    supplied = list(sys.argv[1:] if argv is None else argv)
    if supplied and supplied[0] == "mission":
        from dcsctl.adapters.mission_cli import main as mission_main  # noqa: PLC0415

        return mission_main(supplied[1:])
    parser = argparse.ArgumentParser(prog="joker2", description="Joker 2 companion for DCS World")
    parser.add_argument(
        "--home", type=Path, default=None, help="local chat data directory (overrides --profile)"
    )
    parser.add_argument(
        "--profile",
        choices=("prod", "dev"),
        default="",
        help="select isolated runtime profile: prod (default) or dev",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("mission", help="mission tools and OpenRouter agent; use mission --help")
    up = commands.add_parser(
        "up", help="check setup, install or update hooks, start the local model, open the window"
    )
    up.add_argument("--dcs-dir", type=Path, help="Saved Games DCS profile (default: Settings)")
    up.add_argument("--check", action="store_true", help="only report; change nothing")
    up.add_argument(
        "--probe-auth",
        action="store_true",
        help="verify the active OpenRouter API key against /api/v1/key",
    )
    up.add_argument(
        "--skip-update-check",
        action="store_true",
        help="skip the remote Joker 2 version check on prod startup",
    )
    vc = commands.add_parser(
        "version-check",
        help="check local Joker 2 version against the published GitHub Pages manifest",
    )
    vc_local = vc.add_mutually_exclusive_group()
    vc_local.add_argument(
        "--local-manifest", type=Path, default=None, help="local version.json path"
    )
    vc_local.add_argument(
        "--local-version", type=str, default=None, help="explicit local SemVer string"
    )
    vc.add_argument(
        "--manifest-url",
        type=str,
        default=JOKER_MASTER_VERSION_URL,
        help="remote version.json URL",
    )
    vc.add_argument("--skip-remote", action="store_true", help="skip the remote HTTP check")
    vc.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="HTTP timeout in seconds",
    )
    vc.add_argument("--json", dest="as_json", action="store_true", help="print JSON output")
    vc.add_argument(
        "--strict", action="store_true", help="exit nonzero when offline or update available"
    )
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
    dump = commands.add_parser(
        "dump", help="dump merged controls and physical keyboard/HOTAS keybinds offline or live"
    )
    dump.add_argument("--dcs-dir", type=Path, required=True)
    dump.add_argument("--aircraft", required=True)
    dump.add_argument("--output", type=Path, help="save complete merged control+keybind JSON")
    wf = commands.add_parser(
        "workflows",
        help="list or inspect manual-grounded aircraft workflows hydrated with keybinds",
    )
    wf.add_argument("--dcs-dir", type=Path, required=True)
    wf.add_argument("--aircraft", default="")
    wf.add_argument(
        "--workflow", default="", help="workflow ID or topic (e.g. cold_start, radar_lock)"
    )
    reply = commands.add_parser("reply", help="answer one exact pending request")
    reply.add_argument("id")
    reply.add_argument("--file", type=Path, required=True, help="UTF-8 reply text file (max 32 KB)")
    args = parser.parse_args(argv)
    if args.command == "version-check":
        return _run_version_check(args)
    try:
        home = args.home if args.home is not None else default_home(args.profile)
        profile = args.dcs_dir if args.command in ("up", "open") else None
        if args.command == "up":
            # Read-only until the checks pass: --check must not create the chat store.
            settings = read_settings(home)
            profile = launcher.resolve_profile(args.dcs_dir, settings.dcs_dir)
            checks, report = launcher.preflight_report_flow(
                home,
                profile,
                settings,
                launcher.dcs_running(),
                args.check,
            )
            effective_profile = (
                (
                    args.profile
                    or ("" if args.home is not None else os.environ.get("DCSCTL_PROFILE", ""))
                )
                .strip()
                .lower()
            )
            if effective_profile != "dev" and not args.skip_update_check:
                checks.append(version_check.launch_check())
                report = launcher.format_report(checks)
            if args.probe_auth:
                checks.append(launcher.probe_openrouter_key(credentials.load(home)))
                report = launcher.format_report(checks)
            print(report, flush=True)
            if args.check:
                return 1 if any(c.status == "fail" for c in checks) else 0
        store = ChatStore(home)
        if args.command in ("up", "open"):
            from dcsctl.adapters.chat_ui import launch  # noqa: PLC0415 - Tk optional for relay CLI

            # The window saves the profile; never let a mistyped up --dcs-dir replace it.
            keep = args.command == "open" or (profile is not None and profile.is_dir())
            launch(store, profile if keep else None)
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
        elif args.command == "dump":
            result = dcs_tools.dump_controls(args.dcs_dir, args.aircraft, args.output)
            summary = (
                {
                    "written": str(args.output),
                    "aircraft": result["aircraft"],
                    "total": result["total"],
                    "bound_total": result["bound_total"],
                }
                if args.output
                else result
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        elif args.command == "workflows":
            payload = (
                dcs_tools.get_workflow(args.dcs_dir, args.workflow, args.aircraft)
                if args.workflow.strip()
                else dcs_tools.list_workflows(args.dcs_dir, args.aircraft)
            )
            print(json.dumps(payload, ensure_ascii=False, indent=2))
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
