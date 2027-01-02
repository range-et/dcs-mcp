# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure 3D gaze kinematics, 1-Euro filtering, switch hysteresis, and pinhole projection."""

GazeCategory = Literal["air", "ship", "ground", "airfield"]
GazeCoalition = Literal["hostile", "friendly", "neutral", "unknown"]
SwitchKind = Literal["switch", "rotary", "button", "unknown"]
