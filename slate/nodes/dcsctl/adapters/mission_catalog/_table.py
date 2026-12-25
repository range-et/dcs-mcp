def _table(archive: zipfile.ZipFile, member: str, name: str) -> dict[Any, Any]:
    info = archive.getinfo(member)
    if info.file_size > 2_000_000:
        raise InvalidInputError("Mission table exceeds the literal parser size limit.")
    source = archive.read(member).decode("utf-8-sig")
    match = re.match(r"\s*" + re.escape(name) + r"\s*=", source)
    if not match:
        raise InvalidInputError("Unexpected mission table assignment.")
    return parse("return " + source[match.end() :]).value
