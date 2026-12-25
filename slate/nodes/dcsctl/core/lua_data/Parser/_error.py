def _error(self, offset: int, message: str) -> NoReturn:
    line = self.source.count("\n", 0, offset) + 1
    column = offset - self.source.rfind("\n", 0, offset)
    raise InvalidInputError(f"{message} at line {line}, column {column}.")
