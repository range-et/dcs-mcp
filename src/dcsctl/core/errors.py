# SPDX-License-Identifier: GPL-3.0-or-later
"""Errors with stable machine-readable codes."""

from collections.abc import Sequence
from enum import StrEnum
from typing import ClassVar


class ErrorCode(StrEnum):
    INVALID_INPUT = "invalid_input"
    NOT_FOUND = "not_found"
    IO_ERROR = "io_error"
    NOT_IMPLEMENTED = "not_implemented"
    UNSUPPORTED_PLATFORM = "unsupported_platform"


class DcsctlError(Exception):
    code: ClassVar[ErrorCode]

    def __init__(self, message: str, details: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.message = message
        self.details = tuple(details)


class InvalidInputError(DcsctlError):
    code = ErrorCode.INVALID_INPUT


class NotFoundError(DcsctlError):
    code = ErrorCode.NOT_FOUND


class IoError(DcsctlError):
    code = ErrorCode.IO_ERROR


class NotImplementedCapabilityError(DcsctlError):
    code = ErrorCode.NOT_IMPLEMENTED


class UnsupportedPlatformError(DcsctlError):
    code = ErrorCode.UNSUPPORTED_PLATFORM
