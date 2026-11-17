# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned, hash-bound scalar changes to existing DCS input tables."""

from typing import Literal

from pydantic import Field

from dcsctl.core.models import StrictModel


class ScalarChange(StrictModel):
    path: tuple[str | int, ...] = Field(min_length=1, max_length=64)
    value: str | int | float | bool | None


class FileChange(StrictModel):
    relative_path: str = Field(min_length=1, max_length=1000)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    changes: tuple[ScalarChange, ...] = Field(min_length=1, max_length=1000)


class ChangePlan(StrictModel):
    schema_version: Literal[1]
    files: tuple[FileChange, ...] = Field(min_length=1, max_length=100)


class JournalEntry(StrictModel):
    relative_path: str
    original_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    applied_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    backup_name: str = Field(pattern=r"^\d+\.before$")


class Journal(StrictModel):
    schema_version: Literal[1] = 1
    state: Literal["prepared", "committing", "applied", "restored"]
    entries: tuple[JournalEntry, ...]
