# SPDX-License-Identifier: GPL-3.0-or-later
"""Classify a DCS session from its ``dcs.log`` lines and the bridge hook's status file.

Markers were observed in DCS 2.9.30.28738 logs; other versions may differ.
"""

_COMMAND = re.compile(r"APP \(Main\): Command line: (.*)$")
_LOAD = re.compile(r"Dispatcher \(Main\): loadMission (?!Done)(.+)$")
_PLAYER = re.compile(r"MissionSpawn:spawnLocalPlayer \d+,(.+)$")
_HOOKS_LOADED = re.compile(r"APP \(Main\): Loaded .*\\Scripts\\Hooks\\")
