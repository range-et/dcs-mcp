def parse_bridge_status(text: str) -> dict[str, str]:
    """``key=value`` lines written by the bridge hook; malformed lines are ignored."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            result[key.strip()] = value.strip()
    return result
