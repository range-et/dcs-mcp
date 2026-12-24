# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only manual-grounded aircraft workflow protocols; models choose actions from telemetry."""

PROTOCOL_NOTE = (
    "Read-only procedure guide: do NOT re-search controls already hydrated in resolved_controls. "
    "Observe telemetry_checks via flight_observe or read_telemetry before and after each action, "
    "and issue at most one mission-changing command per turn."
)
