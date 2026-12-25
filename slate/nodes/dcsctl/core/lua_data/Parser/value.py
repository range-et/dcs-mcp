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
