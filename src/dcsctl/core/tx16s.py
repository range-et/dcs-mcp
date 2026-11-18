# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict decoder for the verified seven-axis DCS Cockpit USB layout."""

from dcsctl.core.errors import InvalidInputError

AXES = ("x", "y", "z", "rx", "ry", "rz", "slider1")
# HID descriptor observed from the configured radio, including button padding/battery.
DESCRIPTOR = bytes.fromhex(
    "05010904a1010901a10009300931093209330934093509361500260008751095078102c0"
    "05091901291a150025017501951a81027506950181030506092015002564750895018102c0"
)


def decode(report: bytes) -> dict[str, int]:
    if len(report) != 19:
        raise InvalidInputError("Expected a 19-byte TX16S input report.")
    values = {
        axis: int.from_bytes(report[i * 2 : i * 2 + 2], "little") for i, axis in enumerate(AXES)
    }
    if any(value > 2048 for value in values.values()):
        raise InvalidInputError("TX16S axis outside descriptor range 0..2048.")
    buttons = int.from_bytes(report[14:18], "little")
    if buttons >> 26 or report[18] > 100:
        raise InvalidInputError("Invalid TX16S button padding or battery field.")
    return {**values, "buttons": buttons, "battery_percent": report[18]}
