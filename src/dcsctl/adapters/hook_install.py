# SPDX-License-Identifier: GPL-3.0-or-later
"""Journalled, backup-first installation of the separate GUI hook only."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from dcsctl.adapters.transactions import _atomic, _lock, _read, digest
from dcsctl.core.errors import InvalidInputError
from dcsctl.core.models import StrictModel


class HookJournal(StrictModel):
    version: Literal[1] = 1
    phase: Literal["installing", "installed", "removing", "removed"]
    original: str | None = Field(pattern=r"^[0-9a-f]{64}$")
    installed: str = Field(pattern=r"^[0-9a-f]{64}$")
    previous: str | None = Field(pattern=r"^[0-9a-f]{64}$")


def _safe(root: Path, path: Path) -> None:
    for item in (path, *path.parents):
        if item.is_symlink() or item.is_junction():
            raise InvalidInputError("Linked hook installation paths are refused.")
        if item == root:
            return
    raise InvalidInputError("Hook installation path escapes its profile.")


def _current(path: Path) -> str | None:
    return digest(_read(path)) if path.exists() else None


def _save(path: Path, journal: HookJournal) -> None:
    _atomic(path, journal.model_dump_json(indent=2).encode())


def _finish(journal: HookJournal | None, target: Path, folder: Path) -> HookJournal | None:
    journal_path = folder / "journal.json"
    if journal is None:
        return None
    original_path, payload_path = folder / f"{journal.original}.bin", folder / "payload.bin"
    _safe(folder, original_path)
    if journal.original is not None and _current(original_path) != journal.original:
        raise InvalidInputError("Original hook backup is missing or damaged.")
    current = _current(target)
    if journal.phase == "installing":
        if _current(payload_path) != journal.installed:
            raise InvalidInputError("Hook installation payload is missing or damaged.")
        if current not in (journal.previous, journal.installed):
            raise InvalidInputError("Hook changed outside the pending installation.")
        target.parent.mkdir(parents=True, exist_ok=True)
        _atomic(target, _read(payload_path))
        journal = journal.model_copy(update={"phase": "installed"})
        _save(journal_path, journal)
    elif journal.phase == "removing":
        if current not in (journal.installed, journal.original):
            raise InvalidInputError("Hook changed outside the pending removal.")
        if journal.original is None:
            target.unlink(missing_ok=True)
        else:
            _atomic(target, _read(original_path))
        journal = journal.model_copy(update={"phase": "removed"})
        _save(journal_path, journal)

    return journal


def change(
    root: Path, source: bytes | None, *, kind: Literal["bridge", "chat"] = "bridge"
) -> list[str]:
    """Install bytes, or restore the predecessor when source is None.

    Interrupted operations finish their recorded intent before a new operation.
    External edits and damaged backups fail closed. No marker-based ownership guess.
    """
    root = root.absolute()
    if kind not in ("bridge", "chat"):
        raise InvalidInputError("Unknown hook kind.")
    filename = "dcsctl-hook.lua" if kind == "bridge" else "dcsctl-chat-hook.lua"
    target = root / "Scripts" / "Hooks" / filename
    _safe(root, target)
    with _lock(root) as store:
        folder = store / ("hook-install" if kind == "bridge" else "chat-hook-install")
        _safe(root, folder)
        folder.mkdir(exist_ok=True)
        journal_path = folder / "journal.json"
        payload_path = folder / "payload.bin"
        for path in (journal_path, payload_path):
            _safe(root, path)
        journal = (
            HookJournal.model_validate_json(_read(journal_path)) if journal_path.exists() else None
        )

        journal = _finish(journal, target, folder)
        current = _current(target)
        if source is None:
            if journal is None:
                if current is not None:
                    raise InvalidInputError("Hook has no installation journal; leaving it alone.")
                return ["hook is not installed"]
            expected = journal.original if journal.phase == "removed" else journal.installed
            if current != expected:
                raise InvalidInputError("Hook was externally edited; removal refused.")
            if journal.phase != "removed":
                journal = journal.model_copy(update={"phase": "removing"})
                _save(journal_path, journal)
                _finish(journal, target, folder)
            return ["restored the previous hook" if journal.original else "removed the hook"]
        wanted = digest(source)
        if journal is not None and journal.phase == "installed":
            if current != journal.installed:
                raise InvalidInputError("Hook was externally edited; installation refused.")
            if wanted == current:
                return ["hook is already installed"]
            original = journal.original
        else:
            original = current
            if current is not None:
                original_path = folder / f"{current}.bin"
                _safe(root, original_path)
                _atomic(original_path, _read(target))
        _atomic(payload_path, source)
        journal = HookJournal(
            phase="installing", original=original, previous=current, installed=wanted
        )
        _save(journal_path, journal)
        journal = _finish(journal, target, folder)
        return [f"installed {target}; predecessor recorded in {folder}"]
