# SPDX-License-Identifier: GPL-3.0-or-later
"""One catalogue/observation/execution boundary shared by chat and MCP."""

_ON_SFX = ("- on", "- arm", "- master arm", "- fcr", "- opr", "- xmit", "- main pwr", "- open", "- extend", "- down", "- dn")
_OFF_SFX = ("- off", "- safe", "- close", "- retract", "- up")
_REL_KW = ("bomb release", "weapon release", "weapons: release", "store release", "wpn rel", "weapon fire", "gun trigger", "second trigger detent")
_BAD_LOCK = ("harness", "down lock", "dn lock", "lock rel", "ejection safety", "le flaps", "lock view", "lock terrain", "lock pilot", "padlock", "tail wheel", "tailwheel", "canopy", "friction")
_SAFETY_DEMOTE = ("fuel shutoff", "engine cutoff", "engine stop", "canopy jettison", "selective jettison", "emergency jettison", "stores jettison", "tank jettison", "shoulder harness", "harness control", "ejection seat")
_SAFETY_ALLOW = frozenset({"jettison", "cutoff", "shutoff", "harness", "eject", "bailout"})
_FILLER_RE = re.compile(
    r"\b(?:can you|could you|would you|please|took off|take off|taken off|right track|right flight path|on track)\b",
    re.IGNORECASE,
)
_POS_Q = frozenset({"on", "arm", "enable", "engage", "down", "dn", "extend", "open"})
_NEG_Q = frozenset({"off", "safe", "disable", "disengage", "up", "retract", "close"})
_UP_KEEP = frozenset({"gear", "flap", "flaps", "hook", "elev", "elevation", "antenna", "tdc"})
_HACQ_KW = frozenset({"visual", "visually", "helmet", "close", "dogfight", "see"})
