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
