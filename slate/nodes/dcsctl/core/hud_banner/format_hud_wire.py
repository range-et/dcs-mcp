def format_hud_wire(
    banner_id: str, ttl_seconds: int, tone: HudTone, title: str, body: str
) -> str:
    if not _ID_RE.fullmatch(banner_id):
        raise ValueError('Invalid HUD banner ID.')
    if type(ttl_seconds) is not int or not (0 <= ttl_seconds <= HUD_MAX_TTL_S):
        raise ValueError('HUD banner TTL must be 0..30 seconds.')
    if tone not in HUD_TONES:
        raise ValueError('Unsupported HUD tone.')
    clean_title = compact_hud_text(title, HUD_MAX_TITLE_CHARS)
    clean_body = compact_hud_text(body, HUD_MAX_CHARS)
    return f'{banner_id}\n{ttl_seconds}\n{tone}\n{clean_title}\n{clean_body}'
