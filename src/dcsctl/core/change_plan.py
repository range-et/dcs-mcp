# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned, hash-bound scalar and table changes to existing DCS input files."""

from typing import Literal, Self

from pydantic import Field, TypeAdapter, model_validator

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


class TableChange(StrictModel):
    path: tuple[str | int, ...] = Field(min_length=1, max_length=3)
    operation: Literal["insert", "replace", "remove"]
    literal: str | None = Field(default=None, max_length=2_000_000)

    @model_validator(mode="after")
    def _literal_required(self) -> Self:
        if (self.operation == "remove") != (self.literal is None):
            raise ValueError("Only removal omits a literal table.")
        return self


class BindingFileChange(StrictModel):
    relative_path: str = Field(min_length=1, max_length=1000)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reference_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    changes: tuple[ScalarChange | TableChange, ...] = Field(min_length=1, max_length=1000)


class BindingPlan(StrictModel):
    schema_version: Literal[2]
    provenance: str = Field(min_length=1, max_length=2000)
    files: tuple[BindingFileChange, ...] = Field(min_length=1, max_length=100)


type Plan = ChangePlan | BindingPlan
PLAN_ADAPTER: TypeAdapter[Plan] = TypeAdapter(Plan)


class JournalEntry(StrictModel):
    relative_path: str
    original_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    applied_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    backup_name: str = Field(pattern=r"^\d+\.before$")


class Journal(StrictModel):
    schema_version: Literal[1] = 1
    state: Literal["prepared", "committing", "applied", "restoring", "restored"]
    entries: tuple[JournalEntry, ...]
