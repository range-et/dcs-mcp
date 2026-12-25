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
