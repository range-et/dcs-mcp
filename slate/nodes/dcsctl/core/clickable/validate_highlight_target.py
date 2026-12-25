def validate_highlight_target(highlight_id: int, element_name: str) -> str:
    if not 1 <= highlight_id <= 99:
        raise InvalidInputError("Highlight ID must be between 1 and 99.")
    cleaned = element_name.strip()
    if not ELEMENT_RE.fullmatch(cleaned):
        raise InvalidInputError(f"Invalid cockpit element name: {element_name!r}")
    return f"{highlight_id}_{cleaned}"
