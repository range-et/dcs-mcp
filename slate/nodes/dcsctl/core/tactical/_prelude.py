# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure DCS tactical picture models, BRA/clock geometry, GCI brevity, and divert fuel math."""

METERS_PER_NM = 1852.0
FEET_PER_METER = 3.28084
DCS_EVENT_NAMES: dict[int, str] = {1: "SHOT", 2: "HIT", 8: "DEAD"}
GROUP_CALLSIGNS: tuple[str, ...] = ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot")
_GROUND_THREAT_RE = re.compile(
    r"(?<![a-z0-9])(?:1s91|1l13|55g6|kub|buk|osa|9a33\d?|tor|tunguska|shilka|strela|igla|"
    r"s[_-](?:300|125|200|75)[a-z0-9]*|snr[_-]75v|patriot|roland|rapier|gepard|nasams|"
    r"avenger|chaparral|linebacker|vulcan|sa[_-]\d+|sam|ewr|"
    r"hawk[\s_]+(?:sr|tr|ln|pcp|cwar)|str|ln|sr|tr|radar|launcher|zu[_-]23|zsu[a-z0-9]*|aaa|"
    r"btr|bmp|t[_-](?:72|80|90)[a-z0-9]*|ship|frigate|cruiser|destroyer|corvette|boat|"
    r"ural|pbu|kamaz|zil|truck)(?![a-z0-9])"
)
