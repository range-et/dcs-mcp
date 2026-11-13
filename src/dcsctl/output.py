# SPDX-License-Identifier: GPL-3.0-or-later
"""The stable JSON envelope and exit codes for ``dcsctl``.

Every ``--json`` invocation that gets past argument parsing prints exactly one
envelope on stdout. Usage errors are reported by argparse on stderr with exit code 2.
"""

import json
from enum import IntEnum
from typing import Literal

from pydantic import JsonValue

from dcsctl.core.errors import DcsctlError, ErrorCode
from dcsctl.core.models import StrictModel

SCHEMA_VERSION: Literal[1] = 1


class ExitCode(IntEnum):
    OK = 0
    USAGE = 2
    INVALID_INPUT = 3
    NOT_FOUND = 4
    NOT_IMPLEMENTED = 5
    UNSUPPORTED_PLATFORM = 6
    IO_ERROR = 7


EXIT_CODES: dict[ErrorCode, ExitCode] = {
    ErrorCode.INVALID_INPUT: ExitCode.INVALID_INPUT,
    ErrorCode.NOT_FOUND: ExitCode.NOT_FOUND,
    ErrorCode.NOT_IMPLEMENTED: ExitCode.NOT_IMPLEMENTED,
    ErrorCode.UNSUPPORTED_PLATFORM: ExitCode.UNSUPPORTED_PLATFORM,
    ErrorCode.IO_ERROR: ExitCode.IO_ERROR,
}


class ErrorBody(StrictModel):
    code: ErrorCode
    message: str
    details: tuple[str, ...] = ()


class Envelope(StrictModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    command: str
    ok: bool
    result: JsonValue = None
    error: ErrorBody | None = None


def success(command: str, result: JsonValue) -> Envelope:
    return Envelope(command=command, ok=True, result=result)


def failure(command: str, error: DcsctlError) -> Envelope:
    body = ErrorBody(code=error.code, message=error.message, details=error.details)
    return Envelope(command=command, ok=False, error=body)


def to_json(envelope: Envelope) -> str:
    # ASCII-only output stays valid on any Windows console code page.
    return json.dumps(envelope.model_dump(mode="json"), indent=2, ensure_ascii=True)
