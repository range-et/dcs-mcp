# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapter requesting and reading tactical.tsv from the dcsctl bridge hook."""

MAX_TACTICAL_BYTES = 262_144

# Spoken names -> DCS unit types the hook may spawn. Only these types are sent to DCS.
SPAWN_TYPES = {
    "f4e": "F-4E-45MC", "f4": "F-4E-45MC", "phantom": "F-4E-45MC", "f4e45mc": "F-4E-45MC",
    "mig29": "MiG-29A", "mig29a": "MiG-29A", "fulcrum": "MiG-29A",
    "su27": "Su-27", "flanker": "Su-27", "mig21": "MiG-21Bis", "mig21bis": "MiG-21Bis",
    "fishbed": "MiG-21Bis", "f16": "F-16C_50", "f16c": "F-16C_50", "f16c50": "F-16C_50",
    "viper": "F-16C_50", "f15": "F-15C", "f15c": "F-15C", "eagle": "F-15C",
    "f18": "FA-18C_hornet", "fa18": "FA-18C_hornet", "fa18c": "FA-18C_hornet",
    "fa18chornet": "FA-18C_hornet", "hornet": "FA-18C_hornet",
    "f14": "F-14B", "f14b": "F-14B", "tomcat": "F-14B",
}
