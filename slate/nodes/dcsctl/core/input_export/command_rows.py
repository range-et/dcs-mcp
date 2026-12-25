def command_rows(source: str) -> list[list[str]]:
    if len(source.encode("utf-8")) > 4_000_000:
        raise InvalidInputError("Input export exceeds 4 MB.")
    parser = _Rows()
    parser.feed(source)
    if not parser.rows or any(not row[3] for row in parser.rows):
        raise InvalidInputError("No valid four-column DCS input rows found.")
    return parser.rows
