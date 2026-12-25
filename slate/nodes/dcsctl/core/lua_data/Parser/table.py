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
