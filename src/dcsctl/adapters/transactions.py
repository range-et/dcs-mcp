# SPDX-License-Identifier: GPL-3.0-or-later
"""Scoped, backup-first config edits and deterministic rollback of interrupted writes."""

import difflib
import hashlib
import importlib
import os
import re
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from dcsctl.adapters.dcs_runtime import running_dcs
from dcsctl.core.binding_edit import OPERATIONS, validate_edits, validate_new_conflicts
from dcsctl.core.change_plan import BindingFileChange, Journal, JournalEntry, Plan, TableChange
from dcsctl.core.errors import InvalidInputError, IoError
from dcsctl.core.input_export import assignments, command_rows
from dcsctl.core.lua_data import MAX_BYTES, parse


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _target(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if (
        rel.is_absolute()
        or ".." in rel.parts
        or ":" in relative
        or not relative.endswith(".diff.lua")
    ):
        raise InvalidInputError("Target must be a relative .diff.lua inside Config/Input.")
    target = root / rel
    if not target.resolve().is_relative_to(root.resolve()):
        raise InvalidInputError("Target escapes Config/Input.")
    # The target was constructed below root; check exactly that ancestry slice.
    for component in (target, *target.parents[: len(target.parts) - len(root.parts)]):
        if component.is_symlink() or component.is_junction():
            raise InvalidInputError("Linked configuration paths are refused.")
    return target


def _read(path: Path) -> bytes:
    if path.is_symlink() or path.is_junction():
        raise InvalidInputError("Linked transaction files are refused.")
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InvalidInputError("Configuration file exceeds size limit.")
    return data


@dataclass(frozen=True)
class Prepared:
    relative: str
    path: Path
    original: bytes
    replacement: bytes


def _reference_commands(
    dcs_dir: Path, file: BindingFileChange
) -> tuple[set[str], dict[str, list[str]]]:
    relative = Path(file.relative_path)
    if len(relative.parts) != 3 or relative.parts[1] not in ("joystick", "keyboard"):
        raise InvalidInputError("Binding plan needs profile/joystick-or-keyboard/device.diff.lua.")
    root = dcs_dir / "InputLayoutsTxt"
    path = root / relative.parts[0] / (relative.name.removesuffix(".diff.lua") + ".html")
    for item in (path, *path.parents[: len(path.parts) - len(dcs_dir.parts)]):
        if item.is_symlink() or item.is_junction():
            raise InvalidInputError("Linked input reference paths are refused.")
    data = _read(path)
    if digest(data) != file.reference_sha256:
        raise InvalidInputError("Native input reference changed; regenerate the plan.")
    try:
        source = data.decode("utf-8-sig")
        return {row[3] for row in command_rows(source)}, assignments(source)
    except UnicodeError as exc:
        raise InvalidInputError("Native input reference must be UTF-8.") from exc


def _edit(
    text: str, file: BindingFileChange, commands: set[str], reference: dict[str, list[str]]
) -> str:
    paths = [c.path for c in file.changes]
    path_set = set(paths)
    if any(path[:i] in path_set for path in paths for i in range(1, len(path))):
        raise InvalidInputError("Overlapping parent/child edits are refused.")
    original = parse(text)
    validate_edits(original, paths, commands)
    for change in file.changes:
        document = parse(text)
        if isinstance(change, TableChange):
            if len(change.path) == 3 and change.path[2] not in OPERATIONS:
                raise InvalidInputError(
                    "Table edits target groups, commands or binding lists only."
                )
            text = document.table_edit(change.path, change.operation, change.literal)
        else:
            text = document.scalar_edit(change.path, change.value)
    validate_edits(parse(text), paths, commands)
    validate_new_conflicts(original, parse(text), reference)
    return text


def prepare(dcs_dir: Path, plan: Plan) -> list[Prepared]:
    prepared: list[Prepared] = []
    seen: set[str] = set()
    for file in plan.files:
        path = _target(dcs_dir / "Config" / "Input", file.relative_path)
        canonical = str(path.resolve()).casefold()
        if canonical in seen:
            raise InvalidInputError("Plan lists the same target more than once.")
        seen.add(canonical)
        original = _read(path)
        if digest(original) != file.sha256:
            raise InvalidInputError("File changed since plan creation; preview again.")
        try:
            text = original.decode("utf-8")
        except UnicodeError as exc:
            raise InvalidInputError("Only UTF-8 configuration files can be edited.") from exc
        paths = [c.path for c in file.changes]
        if len(set(paths)) != len(paths):
            raise InvalidInputError("Duplicate scalar change path.")
        if isinstance(file, BindingFileChange):
            text = _edit(text, file, *_reference_commands(dcs_dir, file))
        else:
            for change in file.changes:
                text = parse(text).scalar_edit(change.path, change.value)
        parse(text)  # verify the final generated syntax before any writes
        prepared.append(Prepared(file.relative_path, path, original, text.encode("utf-8")))
    return prepared


def preview(dcs_dir: Path, plan: Plan) -> str:
    return "".join(
        "".join(
            difflib.unified_diff(
                file.original.decode("utf-8").splitlines(keepends=True),
                file.replacement.decode("utf-8").splitlines(keepends=True),
                fromfile=file.relative,
                tofile=file.relative,
            )
        )
        for file in prepare(dcs_dir, plan)
    )


def _closed() -> None:
    if running_dcs():
        raise InvalidInputError("Close DCS before changing configuration.")


@contextmanager
def _lock(dcs_dir: Path) -> Iterator[Path]:
    _closed()
    store = dcs_dir / "dcsctl" / "backups"
    if store.resolve() != dcs_dir.resolve() / "dcsctl" / "backups":
        raise InvalidInputError("Linked backup directories are refused.")
    store.mkdir(parents=True, exist_ok=True)
    lock = store / ".lock"
    if lock.is_symlink():
        raise InvalidInputError("Linked lock file is refused.")
    # OS locks are released on process death, so crash recovery never needs to
    # guess whether a PID is alive or delete another process's lock file.
    with lock.open("a+b") as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        module = importlib.import_module("msvcrt" if sys.platform == "win32" else "fcntl")
        try:
            if sys.platform == "win32":
                module.locking(handle.fileno(), module.LK_NBLCK, 1)
            else:
                module.flock(handle.fileno(), module.LOCK_EX | module.LOCK_NB)
        except OSError as exc:
            raise IoError("Another configuration transaction is active.") from exc
        yield store


def _atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _journal(folder: Path, journal: Journal) -> None:
    _atomic(folder / "journal.json", journal.model_dump_json(indent=2).encode("utf-8"))


def _binding_journals(store: Path) -> Iterator[Path]:
    for path in store.glob("*/journal.json"):
        if path.parent.name in ("hook-install", "chat-hook-install"):
            continue  # Separate installer schema; shares only the OS transaction lock.
        if not re.fullmatch(r"[a-f0-9]{32}", path.parent.name):
            raise InvalidInputError("Unexpected backup directory.")
        yield path


def _rollback(dcs_dir: Path, folder: Path, journal: Journal) -> None:
    if folder.resolve() != (dcs_dir.resolve() / "dcsctl" / "backups" / folder.name):
        raise InvalidInputError("Linked transaction directories are refused.")
    if journal.state == "restored":
        return
    originals: list[tuple[Path, bytes, str]] = []
    # Validate every backup and every current file before restoring the first one.
    for entry in journal.entries:
        target = _target(dcs_dir / "Config" / "Input", entry.relative_path)
        data = _read(folder / entry.backup_name)
        if digest(data) != entry.original_sha256:
            raise InvalidInputError("Damaged transaction backup; no restore performed.")
        current_hash = digest(_read(target))
        if current_hash not in (entry.original_sha256, entry.applied_sha256):
            raise InvalidInputError("External file edit detected; refusing to overwrite it.")
        originals.append((target, data, current_hash))
    _journal(folder, journal.model_copy(update={"state": "restoring"}))
    for target, data, expected_hash in originals:
        _closed()
        if digest(_read(target)) != expected_hash:
            raise InvalidInputError("External edit during restore; recovery required.")
        _atomic(target, data)
    _journal(folder, journal.model_copy(update={"state": "restored"}))


def apply(dcs_dir: Path, plan: Plan) -> str:
    _closed()
    prepared = prepare(dcs_dir, plan)
    with _lock(dcs_dir) as store:
        pending = [
            p
            for p in _binding_journals(store)
            if Journal.model_validate_json(_read(p)).state
            in ("prepared", "committing", "restoring")
        ]
        if pending:
            raise InvalidInputError("Interrupted transaction found; run bindings recover first.")
        transaction = uuid.uuid4().hex
        folder = store / transaction
        folder.mkdir()
        entries: list[JournalEntry] = []
        for index, file in enumerate(prepared):
            backup = f"{index}.before"
            _atomic(folder / backup, file.original)
            entries.append(
                JournalEntry(
                    relative_path=file.relative,
                    original_sha256=digest(file.original),
                    applied_sha256=digest(file.replacement),
                    backup_name=backup,
                )
            )
        journal = Journal(state="prepared", entries=tuple(entries))
        _journal(folder, journal)
        journal = journal.model_copy(update={"state": "committing"})
        _journal(folder, journal)
        try:
            for file in prepared:
                _closed()
                if digest(_read(file.path)) != digest(file.original):
                    raise InvalidInputError(
                        "External edit after preview; refusing to overwrite it."
                    )
                _atomic(file.path, file.replacement)
            _journal(folder, journal.model_copy(update={"state": "applied"}))
        except Exception as exc:
            try:
                _rollback(dcs_dir, folder, journal)
            except Exception as recovery:
                raise IoError(
                    f"Transaction {transaction} interrupted; recovery required: {recovery}"
                ) from exc
            raise IoError(f"Transaction {transaction} failed and was rolled back: {exc}") from exc
    return transaction


def restore(dcs_dir: Path, transaction: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{32}", transaction):
        raise InvalidInputError("Invalid backup ID.")
    with _lock(dcs_dir) as store:
        folder = store / transaction
        _rollback(dcs_dir, folder, Journal.model_validate_json(_read(folder / "journal.json")))


def recover(dcs_dir: Path) -> list[str]:
    recovered: list[str] = []
    with _lock(dcs_dir) as store:
        for path in _binding_journals(store):
            journal = Journal.model_validate_json(_read(path))
            if journal.state in ("prepared", "committing", "restoring"):
                _rollback(dcs_dir, path.parent, journal)
                recovered.append(path.parent.name)
    return recovered
