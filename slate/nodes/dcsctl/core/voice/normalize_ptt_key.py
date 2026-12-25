def normalize_ptt_key(value: object) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned in PTT_KEYS or parse_joy_ptt(cleaned) is not None:
            return cleaned
    return 'F8'
