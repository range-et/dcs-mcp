def sanitize_for_speech(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('[Debug]')]
    joined = re.sub(r'(?<=\w)_(?=\w)', ' ', ' '.join(lines))
    cleaned = re.sub(r'[`*_#]+', '', joined).replace(' -> ', ', then ')
    def _unit(m: re.Match[str]) -> str:
        num = m.group(1)
        key = (m.group(2) or m.group(3) or m.group(4) or m.group(5) or m.group(6)).lower()
        sing, plur = _UNIT_FORMS[key]
        tail = ' ' if m.group(6) else ''
        return f'{num} {sing if num in ("1", "1.0") else plur}{tail}'
    cleaned = _SPEECH_UNIT_RE.sub(_unit, cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned[:MAX_SPOKEN_CHARS]
