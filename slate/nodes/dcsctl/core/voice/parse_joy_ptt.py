def parse_joy_ptt(key_name: str) -> tuple[int, int] | None:
    match = _JOY_PTT_RE.fullmatch(key_name.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))
