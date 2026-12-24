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
