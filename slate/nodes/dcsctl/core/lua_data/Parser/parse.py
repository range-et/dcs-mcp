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
