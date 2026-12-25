# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure clickable-cockpit switch parsing, search, and 3D highlight wire validation."""

ELEMENT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ENTRY_RE = re.compile(
    r'elements\s*\[\s*"([A-Za-z0-9_-]{1,64})"\s*\]\s*=\s*[A-Za-z0-9_\.]+\s*\(\s*(?:_{1,2}\(\s*)?"([^"]{1,160})"'
)
CLICKABLE_MOD_DIRS: dict[str, str] = {
    "FA-18C_hornet": "FA-18C",
    "F-16C_50": "F-16C",
    "F-14B": "F14",
    "F-14A-135-GR": "F14",
    "F-14BU": "F14BU",
    "P-51D": "P-51D",
    "P-51D-30-NA": "P-51D",
    "TF-51D": "TF-51D",
    "A-4E-C": "A-4E-C",
    "F-22A": "f-22a",
}
