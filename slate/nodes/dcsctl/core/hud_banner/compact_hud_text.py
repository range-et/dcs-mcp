def compact_hud_text(text: str, max_chars: int = HUD_MAX_CHARS) -> str:
    lines = text.splitlines()
    cleaned_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('[Debug]'):
            continue
        cleaned_lines.append(stripped)
    cleaned = ' '.join(filter(None, cleaned_lines))
    cleaned = re.sub(r'[*_#]', '', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if max_chars < 4:
        return cleaned[: max(0, max_chars)]
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3].rstrip() + '...'
