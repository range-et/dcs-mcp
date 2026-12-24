def compact_hud_text(text: str, max_chars: int = HUD_MAX_CHARS) -> str:
    if max_chars <= 0:
        return ''
    lines = text.splitlines()
    filtered = [line.strip() for line in lines if not line.strip().startswith('[Debug]')]
    cleaned = ' '.join(line for line in filtered if line)
    cleaned = re.sub(r'[\*_#]', '', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    if max_chars < 4:
        return cleaned[:max_chars]
    return cleaned[: max_chars - 3].rstrip() + '...'
