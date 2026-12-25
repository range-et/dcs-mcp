# SPDX-License-Identifier: GPL-3.0-or-later
"""Read installed DCS-BIOS definitions and take bounded, read-only snapshots."""

import hashlib
import json
import math
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import JsonValue, ValidationError

from dcsctl.adapters.bios_mirror import get_mirror
from dcsctl.adapters.dcs_runtime import bridge_status, read_dcsbios
from dcsctl.core.bios_catalog import BiosCatalog, BiosControl, BiosInput, BiosOutput
from dcsctl.core.dcsbios import ExportMemory
from dcsctl.core.errors import InvalidInputError, IoError, NotFoundError

MAX_DEFINITION_BYTES = 8 * 1024 * 1024
_DEFAULT_READ_DCSBIOS = read_dcsbios


def _document(folder: Path, name: str) -> tuple[dict[str, JsonValue], str]:
    if not name or name in (".", "..") or any(c in name for c in "/\\:"):
        raise InvalidInputError("Invalid DCS-BIOS module name.")
    path = folder / f"{name}.json"
    if path.resolve().parent != folder.resolve():
        raise InvalidInputError("DCS-BIOS definition escapes the selected directory.")
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_DEFINITION_BYTES + 1)
    except FileNotFoundError as exc:
        raise NotFoundError(f"Missing DCS-BIOS definition: {path}") from exc
    except OSError as exc:
        raise IoError(f"Cannot read DCS-BIOS definition: {path}") from exc
    if len(data) > MAX_DEFINITION_BYTES:
        raise InvalidInputError("DCS-BIOS definition exceeds size limit.")
    try:
        obj: JsonValue = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise InvalidInputError(f"Malformed DCS-BIOS JSON: {path}") from exc
    if not isinstance(obj, dict):
        raise InvalidInputError(f"DCS-BIOS definition must be an object: {path}")
    return obj, hashlib.sha256(data).hexdigest()


def load_catalog(folder: Path, aircraft: str) -> BiosCatalog:
    aliases, digest = _document(folder, "AircraftAliases")
    modules = aliases.get(aircraft)
    if not isinstance(modules, list) or not modules or len(modules) > 20:
        raise NotFoundError(f"Aircraft {aircraft!r} is not in installed DCS-BIOS aliases.")
    if not all(isinstance(m, str) for m in modules):
        raise InvalidInputError("Invalid aircraft module aliases.")
    names = tuple(dict.fromkeys(["MetadataStart", *[str(m) for m in modules], "MetadataEnd"]))
    hashes = {"AircraftAliases": digest}
    controls: dict[str, BiosControl] = {}
    for name in names:
        document, hashes[name] = _document(folder, name)
        for category, group in document.items():
            if not isinstance(group, dict):
                raise InvalidInputError(f"Invalid category in {name}.")
            for raw in group.values():
                control = _control(raw, name, category)
                if control.identifier in controls:
                    raise InvalidInputError(f"Ambiguous DCS-BIOS identifier: {control.identifier}")
                controls[control.identifier] = control
                if len(controls) > 10000:
                    raise InvalidInputError("Too many DCS-BIOS controls.")
    return BiosCatalog(
        aircraft=aircraft,
        modules=names,
        controls=tuple(controls.values()),
        definition_hashes=hashes,
    )


def _control(raw: JsonValue, module: str, category: str) -> BiosControl:
    if not isinstance(raw, dict):
        raise InvalidInputError("Invalid DCS-BIOS control.")
    outputs, inputs = raw.get("outputs", []), raw.get("inputs", [])
    if not isinstance(outputs, list) or not isinstance(inputs, list):
        raise InvalidInputError("DCS-BIOS inputs/outputs must be lists.")
    if any(not isinstance(v, dict) for v in [*outputs, *inputs]):
        raise InvalidInputError("Invalid DCS-BIOS input/output record.")
    try:
        return BiosControl.model_validate(
            {
                "identifier": raw.get("identifier"),
                "module": module,
                "category": category,
                "description": raw.get("description", ""),
                "control_type": raw.get("control_type", ""),
                "outputs": tuple(
                    BiosOutput.model_validate(
                        {k: v for k, v in o.items() if k in BiosOutput.model_fields}
                    )
                    for o in outputs
                    if isinstance(o, dict)
                ),
                "inputs": tuple(
                    BiosInput.model_validate(
                        {k: v for k, v in i.items() if k in BiosInput.model_fields}
                    )
                    for i in inputs
                    if isinstance(i, dict)
                ),
            }
        )
    except ValidationError as exc:
        raise InvalidInputError(f"Unsupported DCS-BIOS definition in {module}.") from exc


def definitions(dcs_dir: Path) -> Path:
    return dcs_dir / "Scripts" / "DCS-BIOS" / "doc" / "json"


def snapshot(  # noqa: PLR0913 - bounded collection and optional confirmation criteria
    dcs_dir: Path,
    aircraft: str,
    identifiers: list[str],
    seconds: float = 3,
    transport: str = "udp",
    *,
    wait_for_fields: bool = False,
    expected_values: dict[str, int] | None = None,
) -> dict[str, JsonValue]:
    if not math.isfinite(seconds) or not 0 < seconds <= 60:
        raise InvalidInputError("DCS-BIOS read duration must be finite and in (0, 60] seconds.")
    catalog = load_catalog(definitions(dcs_dir), aircraft)
    before = bridge_status(dcs_dir)
    started = time.monotonic()

    use_mirror = (
        transport == "tcp" and read_dcsbios is _DEFAULT_READ_DCSBIOS and bool(before.get("session"))
    )

    def ready(memory: ExportMemory) -> bool:
        for identifier in ["_ACFT_NAME", *identifiers]:
            control = catalog.control(identifier)
            if control is None or not control.outputs or control.outputs[0].read(memory) is None:
                return False
            if identifier != "_ACFT_NAME":
                output = control.outputs[0]
                value = output.read(memory)
                size = min(len(value) + 1, output.max_length) if isinstance(value, str) else 2
                updated = memory.oldest_update(output.address, size)
                if updated is None or (not use_mirror and time.monotonic() - updated > 1):
                    return False
            if (
                expected_values
                and identifier in expected_values
                and control.outputs[0].read(memory) != expected_values[identifier]
            ):
                return False
        if use_mirror:
            frame_at = memory.last_frame_at
            if frame_at is None or time.monotonic() - frame_at > 1.5:
                return False
        return True

    if use_mirror:
        memory, frames = get_mirror().observe_stream(
            before["session"],
            aircraft,
            seconds,
            ready if wait_for_fields else (lambda _m: False),
        )
    else:
        memory, frames = (
            read_dcsbios(seconds, transport, ready)
            if wait_for_fields
            else read_dcsbios(seconds, transport)
        )
    after = bridge_status(dcs_dir)
    finished = time.monotonic()
    name_control = catalog.control("_ACFT_NAME")
    actual = name_control.outputs[0].read(memory) if name_control and name_control.outputs else None
    # Each snapshot owns a new cache. Never carry an old aircraft's bytes between calls.
    changed = before.get("session") != after.get("session")
    mismatch = actual != aircraft
    fields: dict[str, JsonValue] = {}
    for identifier in identifiers:
        control = catalog.control(identifier)
        if control is None or not control.outputs:
            fields[identifier] = {"state": "unsupported", "value": None}
            continue
        output = control.outputs[0]
        value = output.read(memory)
        state = "unobserved" if value is None else "observed"
        size = min(len(value) + 1, output.max_length) if isinstance(value, str) else 2
        updated = memory.oldest_update(output.address, size)
        age = None if updated is None else round(finished - updated, 3)
        if value is not None:
            mirror_live = (
                use_mirror
                and memory.last_frame_at is not None
                and finished - memory.last_frame_at <= 1.5
            )
            state = "fresh" if mirror_live or (age is not None and age <= 1) else "stale"
        if changed or mismatch:
            state, value = "session_mismatch", None
        fields[identifier] = {
            "state": state,
            "value": value,
            "description": output.description,
            "age_seconds": age,
        }
    version_control = catalog.control("DCS_BIOS")
    version = (
        version_control.outputs[0].read(memory)
        if version_control and version_control.outputs
        else None
    )
    return {
        "source": "dcs-bios",
        "version": version,
        "aircraft": actual,
        "requested_aircraft": aircraft,
        "transport": transport,
        "frames": frames,
        "collected_at": datetime.now(UTC).isoformat(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "state": "session_mismatch"
        if changed or mismatch
        else ("observed" if frames else "no_data"),
        "fields": fields,
        "definition_hashes": dict(catalog.definition_hashes),
        "freshness": (
            "per-field age of oldest received byte; stale after 1s; unchanged values may be stale"
        ),
        "session": after.get("session"),
        "session_identity": "supplementary hook" if after.get("session") else "unknown",
    }
