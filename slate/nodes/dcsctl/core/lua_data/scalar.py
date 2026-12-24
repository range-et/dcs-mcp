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
