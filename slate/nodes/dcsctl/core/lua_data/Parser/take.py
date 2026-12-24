def take(self, expected: str | None = None) -> Token:
    token = self.peek()
    if token.kind == "end" or (expected is not None and token.text != expected):
        self._error(token.start, f"Expected {expected or 'value'}")
    self.index += 1
    return token
