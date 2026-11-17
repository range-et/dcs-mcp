# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only override inspection; never pretend overrides are effective defaults."""

from pathlib import Path

from pydantic import JsonValue

from dcsctl.adapters.transactions import _read, digest
from dcsctl.core.errors import InvalidInputError, NotFoundError
from dcsctl.core.input_export import assignments
from dcsctl.core.lua_data import parse


def audit_export(path: Path) -> dict[str, JsonValue]:
    """Audit a native DCS snapshot, preserving source identity for review."""
    with path.open("rb") as stream:
        data = stream.read(4_000_001)
    if len(data) > 4_000_000:
        raise InvalidInputError("Input export exceeds 4 MB.")
    try:
        combos = assignments(data.decode("utf-8-sig"))
    except UnicodeError as exc:
        raise InvalidInputError("Input export is not UTF-8.") from exc
    conflicts: list[JsonValue] = [
        {"combo": key, "commands": list(commands)}
        for key, commands in sorted(combos.items())
        if len(commands) > 1
    ]
    return {
        "path": str(path.resolve()),
        "sha256": digest(data),
        "assigned_combos": len(combos),
        "conflicts": conflicts,
        "limitation": "Point-in-time Make HTML export. Regenerate after configuration changes; "
        "does not check tuning, device identity, or physical operation.",
    }


def inspect(dcs_dir: Path, aircraft: str) -> dict[str, JsonValue]:
    if not aircraft or aircraft in (".", "..") or any(c in aircraft for c in "/\\:"):
        raise InvalidInputError("Invalid aircraft profile name.")
    root = dcs_dir / "Config" / "Input"
    folder = root / aircraft
    if not folder.is_dir():
        raise NotFoundError(f"Input profile not found: {aircraft}")
    files: list[JsonValue] = []
    for path in sorted(folder.glob("*/*.diff.lua")):
        if not path.resolve().is_relative_to(root.resolve()):
            raise InvalidInputError("Linked input profile escapes Config/Input.")
        data = _read(path)
        try:
            document = parse(data.decode("utf-8"))
        except UnicodeError as exc:
            raise InvalidInputError("Input profile is not UTF-8.") from exc
        changes: list[JsonValue] = []
        for kind in ("axisDiffs", "keyDiffs"):
            group = document.value.get(kind, {})
            if not isinstance(group, dict):
                raise InvalidInputError(f"{kind} must be a table.")
            for command, value in group.items():
                if not isinstance(value, dict):
                    raise InvalidInputError("Binding difference must be a table.")
                changes.append(
                    {
                        "command": str(command),
                        "kind": kind,
                        "name": str(value.get("name", "unknown")),
                        "operations": [op for op in ("added", "removed", "changed") if op in value],
                    }
                )
        files.append(
            {
                "path": str(path.relative_to(root)),
                "sha256": digest(data),
                "device": path.stem.removesuffix(".diff"),
                "changes": changes,
            }
        )
    return {
        "aircraft": aircraft,
        "files": files,
        "effective_bindings": False,
        "limitation": (
            "Overrides only. Installed default helpers/command symbols remain unresolved; "
            "Gate A is not met."
        ),
    }


def reference(report: dict[str, JsonValue]) -> str:
    lines = [f"{report['aircraft']} override reference (not a complete effective-binding audit)"]
    files = report.get("files")
    if isinstance(files, list):
        for file in files:
            if not isinstance(file, dict):
                continue
            lines.append(f"\n{file['device']}")
            changes = file.get("changes")
            if isinstance(changes, list):
                lines.extend(
                    f"  {c['name']}: {c['command']} ({c['operations']})"
                    for c in changes
                    if isinstance(c, dict)
                )
    return "\n".join(lines)
