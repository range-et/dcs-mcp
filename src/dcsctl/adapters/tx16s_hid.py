# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only HID access; fixed verified layout, no output/feature reports."""

import hashlib
import importlib
import math
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from dcsctl.core.errors import InvalidInputError, IoError, UnsupportedPlatformError
from dcsctl.core.models import AxisRecording
from dcsctl.core.tx16s import AXES, DESCRIPTOR, decode


def _api() -> Any:
    if sys.platform == "win32":
        return importlib.import_module("hid")
    else:
        raise UnsupportedPlatformError("TX16S HID diagnostics currently support Windows only.")


def _devices() -> dict[str, bytes]:
    return {
        "hid:tx16s:" + hashlib.sha256(d["path"]).hexdigest()[:24]: d["path"]
        for d in _api().enumerate(0x1209, 0x4F54)
        if d.get("usage_page") == 1 and d.get("usage") == 4
    }


@contextmanager
def _open(device: str) -> Iterator[Any]:
    path = _devices().get(device)
    if path is None:
        raise InvalidInputError("TX16S HID device not found; enumerate again.")
    handle = _api().device()
    try:
        handle.open_path(path)
        if bytes(handle.get_report_descriptor()) != DESCRIPTOR:
            raise InvalidInputError(
                "Unsupported TX16S USB layout; radio configuration was not changed."
            )
        yield handle
    finally:
        handle.close()


def devices() -> list[dict[str, Any]]:
    result = []
    for identifier in _devices():
        # Enumeration verifies the descriptor, but never consumes an input report.
        with _open(identifier):
            result.append(
                {
                    "id": identifier,
                    "name": "RadioMaster TX16S (verified DCS Cockpit layout)",
                    "backend": "tx16s-hid",
                    "axes": list(AXES),
                    "buttons": 26,
                    "ranges": {axis: [0, 2048] for axis in AXES},
                    "descriptor_sha256": hashlib.sha256(DESCRIPTOR).hexdigest(),
                    "identity": "USB path hash; may change on reconnect; not a DCS GUID",
                }
            )
    return result


def snapshot(device: str) -> dict[str, int]:
    with _open(device) as handle:
        report = bytes(handle.read(64, 1000))
        if not report:
            raise IoError("No TX16S input report within 1 second.")
        return decode(report)


def sample(device: str, axis: str, seconds: float, phase: str) -> AxisRecording:
    if (
        axis not in AXES
        or not math.isfinite(seconds)
        or not 0 < seconds <= 60
        or phase not in ("rest", "sweep")
    ):
        raise InvalidInputError("Invalid HID axis, duration (0,60], or sample phase.")
    values: list[int] = []
    with _open(device) as handle:
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0 and len(values) < 6000:
            report = bytes(handle.read(64, max(1, min(100, math.ceil(remaining * 1000)))))
            if report:
                values.append(decode(report)[axis])
    if not values:
        raise IoError("No TX16S input reports captured.")
    return AxisRecording(
        schema_version=1,
        device=device,
        axis=axis,
        logical_min=0,
        logical_max=2048,
        self_centering=phase == "rest",
        sweep=tuple(values),
        rest=tuple(values) if phase == "rest" else (),
    )
