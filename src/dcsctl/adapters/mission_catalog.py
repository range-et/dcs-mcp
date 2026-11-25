# SPDX-License-Identifier: GPL-3.0-or-later
"""Read mission briefing/player route as literal data; never execute mission Lua."""

import hashlib
import re
import zipfile
from pathlib import Path
from typing import Any

from dcsctl.core.errors import InvalidInputError
from dcsctl.core.lua_data import parse


def _table(archive: zipfile.ZipFile, member: str, name: str) -> dict[Any, Any]:
    info = archive.getinfo(member)
    if info.file_size > 2_000_000:
        raise InvalidInputError("Mission table exceeds the literal parser size limit.")
    source = archive.read(member).decode("utf-8-sig")
    match = re.match(r"\s*" + re.escape(name) + r"\s*=", source)
    if not match:
        raise InvalidInputError("Unexpected mission table assignment.")
    return parse("return " + source[match.end() :]).value


def briefing(path: Path) -> dict[str, Any]:
    if path.suffix.lower() != ".miz" or not path.is_file():
        raise InvalidInputError("Select an existing .miz mission.")
    if path.stat().st_size > 256_000_000:
        raise InvalidInputError("Mission archive exceeds size limit.")
    with zipfile.ZipFile(path) as archive:
        mission = _table(archive, "mission", "mission")
        dictionary = (
            _table(archive, "l10n/DEFAULT/dictionary", "dictionary")
            if "l10n/DEFAULT/dictionary" in archive.namelist()
            else {}
        )
    players: list[dict[str, Any]] = []

    def visit(value: Any) -> None:
        if not isinstance(value, dict):
            return
        units = value.get("units", {})
        if isinstance(units, dict):
            for unit in units.values():
                if isinstance(unit, dict) and unit.get("skill") in ("Player", "Client"):
                    players.append(
                        {
                            "unit": {
                                key: unit.get(key)
                                for key in ("name", "type", "skill", "x", "y", "heading", "alt")
                            },
                            "route": value.get("route", {}).get("points", {}),
                        }
                    )
        for child in value.values():
            visit(child)

    visit(mission.get("coalition", {}))
    # Expose only the briefing and player routes, not hidden enemy positions or scripts.
    descriptions = {
        key: dictionary.get(mission.get(key), mission.get(key, ""))
        for key in ("descriptionText", "descriptionBlueTask", "descriptionRedTask")
    }
    for player in players:
        player["route"] = [
            {"number": number, **{k: v for k, v in point.items() if k != "task"}}
            for number, point in sorted(player["route"].items())
        ]
    return {
        "path": str(path.resolve()),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "theatre": mission.get("theatre"),
        "briefing": descriptions,
        "players": players,
        "coordinates": "mission x/y correspond to simulator world x/z, metres; heading radians",
    }
