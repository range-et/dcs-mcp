# SPDX-License-Identifier: GPL-3.0-or-later
"""The ``dcsctl`` command line."""

import argparse
import io
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import JsonValue, ValidationError

from dcsctl import __version__
from dcsctl.adapters import (
    actions,
    bindings,
    bios,
    controllers,
    dcs_paths,
    dcs_runtime,
    transactions,
    tx16s_hid,
)
from dcsctl.core import capabilities
from dcsctl.core.axis import analyze_axis
from dcsctl.core.change_plan import PLAN_ADAPTER
from dcsctl.core.env_config import load_dotenv
from dcsctl.core.errors import DcsctlError, InvalidInputError, IoError, NotFoundError
from dcsctl.core.models import AxisRecording, AxisReport, FindingCode
from dcsctl.core.tx16s import AXES as HID_AXES
from dcsctl.output import EXIT_CODES, ExitCode, failure, success, to_json

MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_ERROR_DETAILS = 20

Handler = Callable[[argparse.Namespace], tuple[JsonValue, str]]


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    handler: Handler = args.handler
    command: str = args.command_name
    try:
        result, text = handler(args)
    except (DcsctlError, OSError, ValidationError) as exc:
        error = (
            exc
            if isinstance(exc, DcsctlError)
            else InvalidInputError(str(exc))
            if isinstance(exc, ValidationError)
            else IoError(str(exc))
        )
        if args.json:
            print(to_json(failure(command, error)))
        else:
            print(f"error[{error.code}]: {error.message}", file=sys.stderr)
            for detail in error.details:
                print(f"  {detail}", file=sys.stderr)
        return EXIT_CODES[error.code]
    print(to_json(success(command, result)) if args.json else text)
    return ExitCode.OK


def _parser() -> argparse.ArgumentParser:  # noqa: PLR0915 - command declarations
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the stable JSON envelope")

    parser = argparse.ArgumentParser(
        prog="dcsctl",
        description="Joker tools for DCS World: discovery, bridge, telemetry and controller setup.",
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
    mission_choice = session.add_mutually_exclusive_group(required=True)
    mission_choice.add_argument("--mission", type=Path, help="single-player .miz")
    mission_choice.add_argument("--preset", choices=sorted(dcs_runtime.MISSION_PRESETS))
    session.add_argument("--screenshots", type=Path, help="save phase screenshots here")
    session.add_argument("--hold", type=float, default=20.0, help="seconds to stay in mission")
    session.add_argument("--mission-timeout", type=float, default=600.0)
    session.add_argument("--exit-timeout", type=float, default=120.0)
    session.add_argument("--no-unpause", action="store_true", help="observe briefing, then quit")

    bridge = groups.add_parser("bridge", help="dcsctl Lua hook").add_subparsers(required=True)
    for name, handler in (("install", _bridge_install), ("uninstall", _bridge_uninstall)):
        sub = leaf(bridge, name, f"bridge.{name}", handler, f"{name} the hook (DCS closed)")
        sub.add_argument("--dcs-dir", type=Path, help="DCS Saved Games folder (default: DCS)")

    devices = groups.add_parser("devices", help="game controllers").add_subparsers(required=True)
    device_list = leaf(devices, "list", "devices.list", _devices_list, "list controllers")
    device_list.add_argument("--backend", choices=("winmm", "tx16s-hid"), default="winmm")
    read = leaf(devices, "read", "devices.read", _device_read, "read all TX16S HID axes/buttons")
    read.add_argument("--device", required=True)
    sample = leaf(axis, "sample", "axis.sample", _axis_sample, "bounded controller recording")
    sample.add_argument("--device", required=True)
    sample.add_argument(
        "--axis", required=True, choices=tuple(dict.fromkeys((*controllers.AXES, *HID_AXES)))
    )
    sample.add_argument("--seconds", type=float, default=5)
    sample.add_argument("--phase", choices=("rest", "sweep"), default="sweep")
    sample.add_argument("--output", type=Path, required=True)

    binding_commands = groups.add_parser("bindings", help="DCS control bindings").add_subparsers(
        required=True
    )
    audit = leaf(
        binding_commands, "audit", "bindings.audit", _not_available, "audit (not implemented)"
    )
    audit.add_argument("--aircraft", required=True, help="aircraft input profile, e.g. F-15C")
    exported = leaf(
        binding_commands,
        "audit-export",
        "bindings.audit-export",
        _audit_export,
        "check exact combo conflicts in a DCS Make HTML export",
    )
    exported.add_argument("file", type=Path)
    reference = leaf(
        binding_commands,
        "reference-export",
        "bindings.reference-export",
        _reference_export,
        "print bindings from a native DCS export",
    )
    reference.add_argument("file", type=Path)
    reference.add_argument("--markdown", action="store_true")
    _binding_parsers(binding_commands, common)

    _bios_parsers(groups, common)
    commands = groups.add_parser("cockpit").add_subparsers(required=True)
    light = commands.add_parser("lights", parents=[common])
    light.set_defaults(handler=_cockpit_light, command_name="cockpit.lights")
    light.add_argument("--aircraft", required=True)
    light.add_argument("--dcs-dir", type=Path)
    light.add_argument("--value", type=int, required=True)
    light.add_argument("--allow-live", action="store_true")
    return parser


def _audit_export(args: argparse.Namespace) -> tuple[JsonValue, str]:
    result = bindings.audit_export(args.file)
    return result, str(result)


def _reference_export(args: argparse.Namespace) -> tuple[JsonValue, str]:
    return bindings.export_reference(args.file, markdown=args.markdown)


def _cockpit_light(args: argparse.Namespace) -> tuple[JsonValue, str]:
    result = actions.set_light(_dcs_dir(args), args.aircraft, args.value, args.allow_live)
    return result, str(result)


def _devices_list(args: argparse.Namespace) -> tuple[JsonValue, str]:
    if args.backend == "tx16s-hid":
        found = tx16s_hid.devices()
        return {"devices": list(found)}, "\n".join(
            f"{d['id']} {d['name']}: 7 axes, 26 buttons" for d in found
        ) or "No TX16S HID controllers found."
    devices = controllers.enumerate_controllers()
    return {"devices": [d.model_dump(mode="json") for d in devices]}, "\n".join(
        f"{d.id} {d.name}: {len(d.axes)} axes, {d.buttons} buttons; connected={d.connected}"
        for d in devices
    ) or "No WinMM controllers found."


def _device_read(args: argparse.Namespace) -> tuple[JsonValue, str]:
    values = tx16s_hid.snapshot(args.device)
    return {"device": args.device, "values": values}, str(values)


def _axis_sample(args: argparse.Namespace) -> tuple[JsonValue, str]:
    sampler = tx16s_hid.sample if args.device.startswith("hid:") else controllers.sample
    recording = sampler(args.device, args.axis, args.seconds, args.phase)
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(recording.model_dump_json(indent=2))
    return {
        "file": str(args.output),
        "samples": len(recording.sweep),
        "phase": args.phase,
        "note": "range coverage needs a deliberate full sweep; rest-only is not a range test",
    }, str(args.output)


def _binding_parsers(
    commands: "argparse._SubParsersAction[argparse.ArgumentParser]", common: argparse.ArgumentParser
) -> None:
    for operation in ("inspect", "reference", "preview", "apply", "restore", "recover"):
        sub = commands.add_parser(operation, parents=[common])
        sub.set_defaults(
            handler=_binding_operation, command_name=f"bindings.{operation}", operation=operation
        )
        sub.add_argument("--dcs-dir", type=Path)
        if operation in ("inspect", "reference"):
            sub.add_argument("--aircraft", required=True)
        elif operation in ("preview", "apply"):
            sub.add_argument("plan", type=Path)
        elif operation == "restore":
            sub.add_argument("backup_id")


def _binding_operation(args: argparse.Namespace) -> tuple[JsonValue, str]:
    dcs_dir = _dcs_dir(args)
    if args.operation in ("inspect", "reference"):
        report = bindings.inspect(dcs_dir, args.aircraft)
        return report, bindings.reference(report)
    if args.operation == "restore":
        transactions.restore(dcs_dir, args.backup_id)
        return {"restored": args.backup_id}, f"Restored {args.backup_id}"
    if args.operation == "recover":
        recovered = transactions.recover(dcs_dir)
        return {"recovered": list(recovered)}, str(recovered)
    with args.plan.open("rb") as handle:
        data = handle.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise InvalidInputError("Change plan exceeds size limit.")
    plan = PLAN_ADAPTER.validate_json(data)
    if args.operation == "preview":
        diff = transactions.preview(dcs_dir, plan)
        return {"diff": diff}, diff
    transaction = transactions.apply(dcs_dir, plan)
    return {"backup_id": transaction}, f"Applied; backup {transaction}"


def _bios_parsers(
    groups: "argparse._SubParsersAction[argparse.ArgumentParser]", common: argparse.ArgumentParser
) -> None:
    for group, command, handler in (
        ("bios", "controls", _bios_controls),
        ("telemetry", "snapshot", _telemetry_snapshot),
    ):
        commands = groups.add_parser(group).add_subparsers(required=True)
        sub = commands.add_parser(command, parents=[common])
        sub.set_defaults(handler=handler, command_name=f"{group}.{command}")
        sub.add_argument("--dcs-dir", type=Path)
        sub.add_argument("--aircraft", required=True)
        if group == "bios":
            sub.add_argument("--filter", default="")
        else:
            sub.add_argument("--field", action="append", dest="fields")
            sub.add_argument("--seconds", type=float, default=3)
            sub.add_argument("--transport", choices=("udp", "tcp"), default="udp")


def _bios_controls(args: argparse.Namespace) -> tuple[JsonValue, str]:
    catalog = bios.load_catalog(bios.definitions(_dcs_dir(args)), args.aircraft)
    controls = [c for c in catalog.controls if args.filter.casefold() in c.identifier.casefold()]
    return {
        "aircraft": catalog.aircraft,
        "controls": [c.model_dump(mode="json") for c in controls],
        "definition_hashes": dict(catalog.definition_hashes),
    }, "\n".join(
        f"{c.identifier}: {len(c.inputs)} inputs, {len(c.outputs)} outputs" for c in controls
    )


def _telemetry_snapshot(args: argparse.Namespace) -> tuple[JsonValue, str]:
    result = bios.snapshot(
        _dcs_dir(args),
        args.aircraft,
        args.fields or ["_ACFT_NAME", "DCS_BIOS", "ALT_MSL_FT", "HDG_DEG"],
        args.seconds,
        args.transport,
    )
    return result, str(result)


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
    install = dcs_runtime.find_install()
    mission = dcs_runtime.preset_mission(install, args.preset) if args.preset else args.mission
    events = dcs_runtime.run_session(
        install,
        _dcs_dir(args),
        mission,
        args.screenshots,
        dcs_runtime.SessionLimits(
            hold=args.hold,
            mission_timeout=args.mission_timeout,
            exit_timeout=args.exit_timeout,
            unpause=not args.no_unpause,
        ),
    )
    phases = {event.event for event in events}
    expected = "left paused" if args.no_unpause else "flying"
    if (
        expected not in phases
        or "exited" not in phases
        or phases.intersection({"timeout", "still paused", "still running"})
    ):
        raise IoError(
            "DCS session did not complete the requested lifecycle.",
            details=[event.model_dump_json() for event in events],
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
