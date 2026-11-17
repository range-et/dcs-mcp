# SPDX-License-Identifier: GPL-3.0-or-later
"""Read DCS Make HTML snapshots without evaluating installed input scripts."""

from collections import defaultdict
from html.parser import HTMLParser

from dcsctl.core.errors import InvalidInputError


class _Rows(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.row: list[str] = []
        self.cell: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.row = []
        if tag == "td":
            self.cell = ""

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self.cell is not None:
            self.row.append(self.cell.strip())
            self.cell = None
        if tag == "tr" and len(self.row) == 4:
            self.rows.append(self.row)


def assignments(source: str) -> dict[str, list[str]]:
    """Return exact combos -> command hashes; modifiers remain part of each combo.

    This is a point-in-time export, not proof of current configuration or calibration.
    """
    if len(source.encode("utf-8")) > 4_000_000:
        raise InvalidInputError("Input export exceeds 4 MB.")
    parser = _Rows()
    parser.feed(source)
    if not parser.rows:
        raise InvalidInputError("No four-column DCS input rows found.")
    result: dict[str, list[str]] = defaultdict(list)
    for combos, _name, _category, command in parser.rows:
        if not command:
            raise InvalidInputError("Input row has no command hash.")
        for combo in combos.split(";"):
            key = combo.strip()
            if key and command not in result[key]:
                result[key].append(command)
    return dict(result)
