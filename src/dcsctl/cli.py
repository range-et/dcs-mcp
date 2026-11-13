# SPDX-License-Identifier: GPL-3.0-or-later
"""The ``dcsctl`` command line."""

import argparse
import io
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import JsonValue, ValidationError

from dcsctl import __version__
from dcsctl.adapters import dcs_paths, dcs_runtime
from dcsctl.core import capabilities
from dcsctl.core.axis import analyze_axis
from dcsctl.core.errors import DcsctlError, InvalidInputError, IoError, NotFoundError
from dcsctl.core.models import AxisRecording, AxisReport, FindingCode
from dcsctl.output import EXIT_CODES, ExitCode, failure, success, to_json

MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_ERROR_DETAILS = 20

Handler = Callable[[argparse.Namespace], tuple[JsonValue, str]]


def main(argv: Sequence[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    handler: Handler = args.handler
    command: str = args.command_name
    try:
        result, text = handler(args)
    except DcsctlError as error:
        if args.json:
            print(to_json(failure(command, error)))
        else:
            print(f"error[{error.code}]: {error.message}", file=sys.stderr)
            for detail in error.details:
                print(f"  {detail}", file=sys.stderr)
        return EXIT_CODES[error.code]
    print(to_json(success(command, result)) if args.json else text)
    return ExitCode.OK


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the stable JSON envelope")

    parser = argparse.ArgumentParser(
        prog="dcsctl", description="Local controller-setup companion for DCS World."
    )
    parser.add_argument("--version", action="version", version=f"dcsctl {__version__}")
    groups = parser.add_subparsers(title="commands", required=True)

    def leaf(
        subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]",
        name: str,
        command: str,
        handler: Handler,
        help_text: str,
    ) -> argparse.ArgumentParser:
        sub = subparsers.add_parser(name, parents=[common], help=help_text)
        sub.set_defaults(handler=handler, command_name=command)
        return sub

    leaf(groups, "capabilities", "capabilities", _capabilities, "list what this build can do")

    axis = groups.add_parser("axis", help="axis diagnostics").add_subparsers(required=True)
    analyze = leaf(axis, "analyze", "axis.analyze", _axis_analyze, "analyze a recorded axis file")
    analyze.add_argument("file", type=Path, help="AxisRecording JSON file")

    dcs = groups.add_parser("dcs", help="DCS installation discovery").add_subparsers(required=True)
    locate = leaf(dcs, "locate", "dcs.locate", _dcs_locate, "list DCS Saved Games folders")
    locate.add_argument("--saved-games", type=Path, help="inspect this directory instead")

    status = leaf(dcs, "status", "dcs.status", _dcs_status, "install, processes, session phase")
    status.add_argument("--dcs-dir", type=Path, help="DCS Saved Games folder (default: DCS)")
    session = leaf(dcs, "session", "dcs.session", _dcs_session, "run one SP mission, then quit")
    session.add_argument("--dcs-dir", type=Path, help="DCS Saved Games folder (default: DCS)")
    session.add_argument("--mission", type=Path, required=True, help="single-player .miz")
    session.add_argument("--screenshots", type=Path, help="save phase screenshots here")
    session.add_argument("--hold", type=float, default=20.0, help="seconds to stay in mission")

    bridge = groups.add_parser("bridge", help="dcsctl Lua hook").add_subparsers(required=True)
    for name, handler in (("install", _bridge_install), ("uninstall", _bridge_uninstall)):
        sub = leaf(bridge, name, f"bridge.{name}", handler, f"{name} the hook (DCS closed)")
        sub.add_argument("--dcs-dir", type=Path, help="DCS Saved Games folder (default: DCS)")

    devices = groups.add_parser("devices", help="game controllers").add_subparsers(required=True)
    leaf(devices, "list", "devices.list", _not_available, "list controllers (not implemented)")

    bindings = groups.add_parser("bindings", help="DCS control bindings").add_subparsers(
        required=True
    )
    audit = leaf(bindings, "audit", "bindings.audit", _not_available, "audit (not implemented)")
    audit.add_argument("--aircraft", required=True, help="aircraft input profile, e.g. F-15C")

    return parser


def _capabilities(args: argparse.Namespace) -> tuple[JsonValue, str]:
    caps = capabilities.CAPABILITIES
    lines = [f"{c.id:<20} {c.status:<16} phase {c.phase}  {c.summary}" for c in caps]
    return {"capabilities": [c.model_dump(mode="json") for c in caps]}, "\n".join(lines)


def _axis_analyze(args: argparse.Namespace) -> tuple[JsonValue, str]:
    capabilities.require("axis.analyze", sys.platform)
    path: Path = args.file
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_INPUT_BYTES + 1)
    except FileNotFoundError as exc:
        raise NotFoundError(f"File not found: {path}") from exc
    except OSError as exc:
        raise IoError(f"Cannot read {path}: {exc.strerror or exc}") from exc
    if len(data) > MAX_INPUT_BYTES:
        raise InvalidInputError(f"{path} is larger than {MAX_INPUT_BYTES} bytes.")
    try:
        recording = AxisRecording.model_validate_json(data)
    except ValidationError as exc:
        details = [
            f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}"
            for e in exc.errors(include_url=False)[:MAX_ERROR_DETAILS]
        ]
        raise InvalidInputError(f"{path} is not a valid axis recording.", details) from exc
    report = analyze_axis(recording)
    return report.model_dump(mode="json"), _format_axis_report(report)


def _dcs_locate(args: argparse.Namespace) -> tuple[JsonValue, str]:
    capabilities.require("dcs.locate", sys.platform)
    saved_games: Path = args.saved_games or dcs_paths.saved_games_dir()
    try:
        found = dcs_paths.find_dcs_user_dirs(saved_games)
    except OSError as exc:
        raise IoError(f"Cannot list {saved_games}: {exc.strerror or exc}") from exc
    result: JsonValue = {
        "saved_games": str(saved_games),
        "user_dirs": [d.model_dump(mode="json") for d in found],
    }
    if not found:
        return result, f"No DCS user directories in {saved_games}"
    lines = [f"Saved Games: {saved_games}"]
    for d in found:
        profiles = ", ".join(d.input_profiles) if d.input_profiles else "none"
        lines.append(f"  {d.name}: Config/Input {'present' if d.has_input_config else 'absent'}")
        lines.append(f"    input profiles: {profiles}")
    return result, "\n".join(lines)


def _dcs_dir(args: argparse.Namespace) -> Path:
    given: Path | None = args.dcs_dir
    return given if given is not None else dcs_paths.saved_games_dir() / "DCS"


def _dcs_status(args: argparse.Namespace) -> tuple[JsonValue, str]:
    capabilities.require("dcs.session", sys.platform)
    install = dcs_runtime.find_install()
    procs = dcs_runtime.running_dcs()
    dcs_dir = _dcs_dir(args)
    log = dcs_runtime.log_state(dcs_dir)
    bridge = dcs_runtime.bridge_status(dcs_dir)
    result: JsonValue = {
        "install": install.model_dump(mode="json"),
        "processes": [p.model_dump(mode="json") for p in procs],
        "log": log.model_dump(mode="json"),
        "bridge": dict(bridge),
    }
    text = "\n".join(
        [
            f"DCS {install.version} at {install.path}",
            f"running: {', '.join(str(p.pid) for p in procs) or 'no'}",
            f"last log phase: {log.phase} (aircraft {log.player_aircraft})",
            f"bridge: {bridge.get('phase', 'no status')} {bridge.get('last', '')}",
        ]
    )
    return result, text


def _dcs_session(args: argparse.Namespace) -> tuple[JsonValue, str]:
    capabilities.require("dcs.session", sys.platform)
    events = dcs_runtime.run_session(
        dcs_runtime.find_install(),
        _dcs_dir(args),
        args.mission,
        args.screenshots,
        dcs_runtime.SessionLimits(hold=args.hold),
    )
    return (
        {"events": [e.model_dump(mode="json") for e in events]},
        "\n".join(f"{e.t:7.1f}s {e.event}: {e.detail}" for e in events),
    )


def _bridge_change(args: argparse.Namespace, install: bool) -> tuple[JsonValue, str]:
    capabilities.require("dcs.session", sys.platform)
    if dcs_runtime.running_dcs():
        raise InvalidInputError("Close DCS before changing hooks; DCS loads them only at start.")
    dcs_dir = _dcs_dir(args)
    if not dcs_dir.is_dir():
        raise NotFoundError(f"Not a directory: {dcs_dir}")
    change = dcs_runtime.install_bridge if install else dcs_runtime.uninstall_bridge
    notes = change(dcs_dir)
    return {"changes": list(notes)}, "\n".join(notes) or "nothing to change"


def _bridge_install(args: argparse.Namespace) -> tuple[JsonValue, str]:
    return _bridge_change(args, install=True)


def _bridge_uninstall(args: argparse.Namespace) -> tuple[JsonValue, str]:
    return _bridge_change(args, install=False)


def _not_available(args: argparse.Namespace) -> tuple[JsonValue, str]:
    capabilities.require(args.command_name, sys.platform)
    raise AssertionError(f"{args.command_name} must be marked not_implemented")  # pragma: no cover


_FINDING_TEXT = {
    FindingCode.LOW_END_NOT_REACHED: "low end of travel not reached (lowest {:+.1%})",
    FindingCode.HIGH_END_NOT_REACHED: "high end of travel not reached (highest {:+.1%})",
    FindingCode.REST_NOISE: "movement at rest: {:.2%} peak-to-peak",
    FindingCode.CENTER_OFFSET: "rest position off center by {:+.2%}",
}


def _format_axis_report(r: AxisReport) -> str:
    lines = [
        f"{r.device} / {r.axis} ({'self-centering' if r.self_centering else 'non-centering'})",
        f"  samples: {r.rest_samples} rest, {r.sweep_samples} sweep",
        f"  sweep: {r.sweep_low:+.1%} to {r.sweep_high:+.1%} of half-range "
        f"(coverage {r.range_coverage:.1%})",
    ]
    if r.rest_peak_to_peak is not None:
        lines.append(f"  rest noise: {r.rest_peak_to_peak:.2%} peak-to-peak")
    if r.center_offset is not None:
        lines.append(f"  center offset: {r.center_offset:+.2%}")
    if r.suggested_deadzone_percent is not None:
        lines.append(
            f"  suggested deadzone: {r.suggested_deadzone_percent}% of half-range "
            "(DCS Axis Tune mapping unverified)"
        )
    if r.findings:
        lines.append("  findings:")
        lines.extend(f"    - {_FINDING_TEXT[f.code].format(f.value)}" for f in r.findings)
    else:
        lines.append("  findings: none")
    return "\n".join(lines)
