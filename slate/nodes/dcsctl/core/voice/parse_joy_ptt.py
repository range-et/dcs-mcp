_JUST_PTT_RE = re.compile(r'^Joy(\d{1,2}):Btn(\d{1,2})$')

def parse_joy_ptt(key_name: str) -> tuple[int, int] | None:
    match = _JUST_PTT_RE.fullmatch(key_name.strip())
    if not match:
        return None
    slot, btn = int(match.group(1)), int(match.group(2))
    return (slot, btn) if slot <= 15 and btn <= 32 else None
