# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, non-executing Lua table parser retaining spans for surgical scalar edits.

Only literal tables and `local name = TABLE; return name` / `return TABLE` are accepted.
Functions, helpers, includes, arithmetic and metatables are never evaluated.
"""

import math
import re
from dataclasses import dataclass
from typing import Literal, NoReturn

from dcsctl.core.errors import InvalidInputError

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


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Document:
    source: str
    value: dict[str | int, LuaValue]
    spans: dict[DataPath, tuple[int, int]]
    members: dict[DataPath, tuple[int, int, tuple[int, int] | None]]
    implicit_tables: frozenset[DataPath]

    def at(self, path: DataPath) -> LuaValue:
        current: LuaValue = self.value
        for key in path:
            if not isinstance(current, dict) or key not in current:
                raise InvalidInputError("Edit target does not exist.")
            current = current[key]
        return current

    def table_edit(
        self,
        path: DataPath,
        operation: Literal["insert", "replace", "remove"],
        literal: str | None = None,
    ) -> str:
        """Edit one explicit table member, preserving bytes outside that member.

        Insert/replace accept a literal table only. Implicit arrays cannot be inserted
        into or have members removed: their keys would silently change on reparse.
        """
        if not path or type(path[-1]) not in (str, int):
            raise InvalidInputError("Table edit needs a string or integer member path.")
        parent = self.at(path[:-1])
        if not isinstance(parent, dict):
            raise InvalidInputError("Table edit parent must be a table.")
        exists = path[-1] in parent
        if (operation == "insert" and exists) or (operation != "insert" and not exists):
            raise InvalidInputError("Table edit target existence does not match operation.")
        if operation in ("insert", "remove") and path[:-1] in self.implicit_tables:
            raise InvalidInputError("Cannot insert/remove members of an implicit array.")
        if operation == "remove":
            if literal is not None:
                raise InvalidInputError("Removal cannot include a replacement literal.")
            start, end, separator = self.members[path]
            source = self.source
            if separator is not None:
                a, b = separator
                source = source[:a] + source[b:]
            return source[:start] + source[end:]
        if literal is None:
            raise InvalidInputError("Insert/replace needs a literal table.")
        parsed = parse("return " + literal)  # bounded, non-executing, table-only validation
        a, b = parsed.spans[()]
        literal = parsed.source[a:b]
        if operation == "replace":
            if not isinstance(self.at(path), dict):
                raise InvalidInputError("Table replacement cannot replace a scalar.")
            start, end = self.spans[path]
            return self.source[:start] + literal + self.source[end:]
        start, _ = self.spans[path[:-1]]
        member = f" [{scalar(path[-1])}] = {literal},"
        return self.source[: start + 1] + member + self.source[start + 1 :]

    def scalar_edit(self, path: DataPath, value: str | int | float | bool | None) -> str:
        if not path or path not in self.spans:
            raise InvalidInputError("Scalar edit target does not exist.")
        current: LuaValue = self.value
        for key in path:
            if not isinstance(current, dict) or key not in current:
                raise InvalidInputError("Invalid edit path.")
            current = current[key]
        if isinstance(current, dict):
            raise InvalidInputError("Scalar edits cannot replace a whole table.")
        start, end = self.spans[path]
        return self.source[:start] + scalar(value) + self.source[end:]


def scalar(value: str | int | float | bool | None) -> str:
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        for char, escape in (("\n", r"\n"), ("\r", r"\r"), ("\t", r"\t")):
            escaped = escaped.replace(char, escape)
        if any(ord(c) < 32 for c in escaped):
            raise InvalidInputError("Unsupported control character in Lua string.")
        return '"' + escaped + '"'
    if not math.isfinite(value):
        raise InvalidInputError("Lua numeric value must be finite.")
    return str(value)


def _string(text: str) -> str:
    content = text[1:-1]
    result: list[str] = []
    index = 0
    escapes = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\f",
        "v": "\v",
        "a": "\a",
        "\\": "\\",
        '"': '"',
        "'": "'",
    }
    while index < len(content):
        char = content[index]
        index += 1
        if char != "\\":
            if char in "\r\n":
                raise InvalidInputError("Unescaped newline in Lua string.")
            result.append(char)
            continue
        char = content[index]
        index += 1
        if char in escapes:
            result.append(escapes[char])
        elif char in "\r\n":
            # Lua 5.1 quoted strings permit an escaped physical line ending.
            if char == "\r" and index < len(content) and content[index] == "\n":
                index += 1
            result.append("\n")
        elif char.isascii() and char.isdigit():
            digits = char
            while index < len(content) and len(digits) < 3 and content[index] in "0123456789":
                digits += content[index]
                index += 1
            if int(digits) > 255:
                raise InvalidInputError("Lua decimal escape exceeds 255.")
            result.append(chr(int(digits)))
        else:
            raise InvalidInputError("Unsupported Lua string escape.")
    return "".join(result)


class Parser:
    def __init__(self, source: str) -> None:
        if len(source.encode("utf-8")) > MAX_BYTES:
            raise InvalidInputError("Lua data exceeds size limit.")
        self.source = source
        self.tokens: list[Token] = []
        self.spans: dict[DataPath, tuple[int, int]] = {}
        self.members: dict[DataPath, tuple[int, int, tuple[int, int] | None]] = {}
        self.implicit_tables: set[DataPath] = set()
        self.index = 0
        offset = 0
        while offset < len(source):
            match = TOKEN.match(source, offset)
            if match is None:
                self._error(offset, "Unsupported token")
            if match.lastgroup == "number" and len(match.group()) > 64:
                self._error(offset, "Number exceeds size limit")
            if match.lastgroup not in ("space", "comment"):
                self.tokens.append(Token(str(match.lastgroup), match.group(), offset, match.end()))
            if len(self.tokens) > MAX_TOKENS:
                self._error(offset, "Too many tokens")
            offset = match.end()
        self.tokens.append(Token("end", "<end>", offset, offset))

    def _error(self, offset: int, message: str) -> NoReturn:
        line = self.source.count("\n", 0, offset) + 1
        column = offset - self.source.rfind("\n", 0, offset)
        raise InvalidInputError(f"{message} at line {line}, column {column}.")

    def peek(self) -> Token:
        return self.tokens[self.index]

    def take(self, expected: str | None = None) -> Token:
        token = self.peek()
        if token.kind == "end" or (expected is not None and token.text != expected):
            self._error(token.start, f"Expected {expected or 'value'}")
        self.index += 1
        return token

    def parse(self) -> Document:
        if self.peek().text == "local":
            self.take("local")
            name = self.take()
            if name.kind != "name" or name.text in RESERVED:
                self._error(name.start, "Expected local variable name")
            self.take("=")
            value = self.value((), 0)
            if self.peek().text == ";":
                self.take(";")
            self.take("return")
            self.take(name.text)
        else:
            self.take("return")
            value = self.value((), 0)
        if self.peek().text == ";":
            self.take(";")
        if self.peek().kind != "end" or not isinstance(value, dict):
            self._error(self.peek().start, "Expected end of a literal table document")
        return Document(
            self.source, value, self.spans, self.members, frozenset(self.implicit_tables)
        )

    def value(self, path: DataPath, depth: int) -> LuaValue:
        if depth > MAX_DEPTH:
            self._error(self.peek().start, "Lua nesting limit exceeded")
        token = self.take()
        value: LuaValue
        if token.text == "{":
            value = self.table(path, depth)
        elif token.kind == "string":
            value = _string(token.text)
        elif token.kind == "number":
            # The lexer has already validated the grammar and bounded token length.
            if "x" in token.text.lower():
                value = int(token.text, 16)
            elif re.fullmatch(r"-?\d+", token.text):
                value = int(token.text)
            else:
                value = float(token.text)
            if not math.isfinite(value):
                self._error(token.start, "Non-finite number")
            if isinstance(value, float) and value.is_integer():
                value = int(value)
        elif token.text in ("true", "false", "nil"):
            value = {"true": True, "false": False, "nil": None}[token.text]
        else:
            self._error(token.start, "Only literal values are supported")
        self.spans[path] = (token.start, self.tokens[self.index - 1].end)
        return value

    def table(self, path: DataPath, depth: int) -> dict[str | int, LuaValue]:
        table: dict[str | int, LuaValue] = {}
        implicit = 1
        while self.peek().text != "}":
            member_start = self.peek().start
            if self.peek().text == "[":
                self.take("[")
                token = self.take()
                if token.kind == "string":
                    key: str | int = _string(token.text)
                elif token.kind == "number" and re.fullmatch(r"-?\d+", token.text):
                    key = int(token.text)
                else:
                    self._error(token.start, "Table keys must be strings or integer literals")
                self.take("]")
                self.take("=")
            elif self.peek().kind == "name" and self.tokens[self.index + 1].text == "=":
                if self.peek().text in RESERVED:
                    self._error(self.peek().start, "Reserved word cannot be a bare table key")
                key = self.take().text
                self.take("=")
            else:
                key = implicit
                implicit += 1
                self.implicit_tables.add(path)
            if key in table:
                self._error(self.peek().start, "Duplicate table key")
            table[key] = self.value((*path, key), depth + 1)
            member_end = self.tokens[self.index - 1].end
            if self.peek().text not in (",", ";", "}"):
                self._error(self.peek().start, "Expected comma or closing brace")
            separator = None
            if self.peek().text in (",", ";"):
                token = self.take()
                separator = (token.start, token.end)
            self.members[(*path, key)] = (member_start, member_end, separator)
        self.take("}")
        return table


def parse(source: str) -> Document:
    return Parser(source).parse()
