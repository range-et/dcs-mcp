def normalize_ptt_key(value: object) -> str:
    """Normalize a stored PTT key name to a supported key, defaulting to F8."""
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned in PTT_KEYS:
            return cleaned
    return "F8"
