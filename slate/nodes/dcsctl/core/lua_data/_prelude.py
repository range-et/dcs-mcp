# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, non-executing Lua table parser retaining spans for surgical scalar edits.

Only literal tables and `local name = TABLE; return name` / `return TABLE` are accepted.
Functions, helpers, includes, arithmetic and metatables are never evaluated.
"""

type LuaValue = str | int | float | bool | dict[str | int, LuaValue] | None
type DataPath = tuple[str | int, ...]
MAX_BYTES, MAX_TOKENS, MAX_DEPTH = 2_000_000, 100_000, 64
RESERVED = frozenset(
    [
        "and",
        "break",
        "do",
        "else",
        "elseif",
        "end",
        "false",
        "for",
        "function",
        "if",
        "in",
        "local",
        "nil",
        "not",
        "or",
        "repeat",
        "return",
        "then",
        "true",
        "until",
        "while",
    ]
)
TOKEN = re.compile(
    r"(?P<space>\s+)|(?P<comment>--[^\r\n]*)|"
    r"""(?P<string>"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*')|"""
    r"(?P<number>-?(?:0[xX][0-9a-fA-F]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?))|"
    r"(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<symbol>[{}\[\]=,;])"
)
