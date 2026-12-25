def ptt_vk_code(key_name: str) -> int | None:
    """Return the Windows virtual-key code for a configured PTT key name, or None."""
    return PTT_KEYS.get(key_name.strip())
