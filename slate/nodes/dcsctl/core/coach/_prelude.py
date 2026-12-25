# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure dual-mode step-gated workflow coach state machine and safe telemetry evaluator."""

CoachMode = Literal["coach", "agent"]
_CHECK_RE = re.compile(r"^([A-Za-z0-9_.]+)\s*(>=|<=|>|<|==)\s*(-?\d+(?:\.\d+)?)$")
