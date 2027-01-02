# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-module universal RadarState types, threat scoring constants, and state-delta solver."""

RadarPower = Literal["unknown", "off", "stby", "opr"]
RadarIntent = Literal["gaze", "nearest", "all_tws", "cycle"]

RADAR_SCALES_NM: tuple[int, ...] = (10, 20, 40, 80, 160)

_FIGHTER_TOKENS: tuple[str, ...] = (
    "mig-",
    "su-27",
    "su-30",
    "su-33",
    "su-35",
    "j-11",
    "jf-17",
    "f-14",
    "f-15",
    "f-16",
    "fa-18",
    "f/a-18",
    "f-22",
    "f-4",
    "f-5",
    "m-2000",
    "mirage",
    "typhoon",
    "eurofighter",
    "f-1 ",
    "f1",
    "viggen",
    "ajs37",
)

_STRIKER_TOKENS: tuple[str, ...] = (
    "su-24",
    "su-25",
    "su-34",
    "tu-22",
    "tu-95",
    "tu-142",
    "tu-160",
    "b-1",
    "b-52",
    "tornado",
    "f-111",
    "a-10",
    "av-8",
    "av8",
    "harrier",
    "a-4",
)

_SUPPORT_TOKENS: tuple[str, ...] = (
    "a-50",
    "e-2",
    "e-3",
    "kj-2000",
    "il-76",
    "il-78",
    "kc-",
    "s-3",
    "c-130",
    "c-17",
    "an-26",
    "an-30",
    "yak-40",
)

_HELI_TOKENS: tuple[str, ...] = (
    "ka-50",
    "ka-52",
    "mi-24",
    "mi-28",
    "mi-8",
    "ah-64",
    "ah-1",
    "uh-1",
    "uh-60",
    "sh-60",
    "ch-47",
    "sa342",
    "oh-58",
)
