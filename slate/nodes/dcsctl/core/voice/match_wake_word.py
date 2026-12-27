def match_wake_word(text: str) -> str | None:
    match = WAKE_RE.match(text)
    if match is None:
        return None
    return text[match.end():].strip()
