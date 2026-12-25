# SPDX-License-Identifier: GPL-3.0-or-later
"""Aircraft families and reviewed semantic mappings, independent of transport or models."""

FC3 = frozenset(
    {
        "F-15C",
        "A-10A",
        "Su-25",
        "Su-25T",
        "Su-27",
        "Su-33",
        "J-11A",
        "MiG-29A",
        "MiG-29G",
        "MiG-29S",
        "F-5E-3_FC",
        "F-86F_FC",
        "MiG-15bis_FC",
    }
)
F14 = frozenset({"F-14A-135-GR", "F-14B", "F-14BU"})
FA18 = frozenset({"FA-18C_hornet"})
F16 = frozenset({"F-16C_50"})
A4E = frozenset({"A-4E-C"})
F22 = frozenset({"F-22A"})
P51 = frozenset({"P-51D", "P-51D-30-NA", "TF-51D"})
AFTERBURNING = (
    (FC3 - {"A-10A", "Su-25", "Su-25T", "F-86F_FC", "MiG-15bis_FC"}) | F14 | FA18 | F16 | F22
)
