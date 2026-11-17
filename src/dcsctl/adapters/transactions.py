# SPDX-License-Identifier: GPL-3.0-or-later
"""Scoped, backup-first scalar edits and deterministic rollback of interrupted writes."""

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
from dcsctl.core.change_plan import ChangePlan, Journal, JournalEntry
from dcsctl.core.errors import InvalidInputError, IoError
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
    for component in (target, *target.parents):
        if component == root.parent:
            break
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


def prepare(dcs_dir: Path, plan: ChangePlan) -> list[Prepared]:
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
        for change in file.changes:
            text = parse(text).scalar_edit(change.path, change.value)
        parse(text)  # verify the final generated syntax before any writes
        prepared.append(Prepared(file.relative_path, path, original, text.encode("utf-8")))
    return prepared


def preview(dcs_dir: Path, plan: ChangePlan) -> str:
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
    for target, data, expected_hash in originals:
        _closed()
        if digest(_read(target)) != expected_hash:
            raise InvalidInputError("External edit during restore; recovery required.")
        _atomic(target, data)
    _journal(folder, journal.model_copy(update={"state": "restored"}))


def apply(dcs_dir: Path, plan: ChangePlan) -> str:
    _closed()
    prepared = prepare(dcs_dir, plan)
    with _lock(dcs_dir) as store:
        pending = [
            p
            for p in store.glob("*/journal.json")
            if Journal.model_validate_json(_read(p)).state in ("prepared", "committing")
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
        for path in store.glob("*/journal.json"):
            if not re.fullmatch(r"[a-f0-9]{32}", path.parent.name):
                raise InvalidInputError("Unexpected backup directory.")
            journal = Journal.model_validate_json(_read(path))
            if journal.state in ("prepared", "committing"):
                _rollback(dcs_dir, path.parent, journal)
                recovered.append(path.parent.name)
    return recovered
