def sanitize_for_speech(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('[Debug]')]
    joined = re.sub(r'(?<=\w)_(?=\w)', ' ', ' '.join(lines))
    m_chk = re.match(r'^Executed\s+checklist\s+([^:]+):\s*[^.]+\.(?:\s*(.*))?$', joined, flags=re.IGNORECASE)
    if m_chk:
        joined = (m_chk.group(2) or '').strip() or f'{m_chk.group(1).strip()} complete.'
    cleaned = re.sub(r'\s*\[Keybind:[^\]]*\]', '', joined)
    cleaned = re.sub(r'\s*Solver cells:\s*[^.]+\.?', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s*Aircraft effect unverified;\s*no retry\.?', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'Command not confirmed:\s*Potential momentary control[^.]*\.{1,2}\s*(?:No automatic retry\.?)?', 'Control unavailable.', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s*No automatic retry\.?', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r':\s*sent and released\.?', ': sent.', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\s*\(ok\)', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'[`*_#]+', '', cleaned).replace(' -> ', ', then ')
    cleaned = re.sub(r'\bBRAA\s+(\d{3})/(\d+(?:\.\d+)?)', r'BRAA \1 for \2', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\btemp\s+(\d+(?:\.\d+)?)C\b', r'temp \1 degrees Celsius', cleaned)
    cleaned = re.sub(r'\bdist\s+(\d+(?:\.\d+)?)m\b', lambda m: f"dist {m.group(1)} {'meter' if m.group(1) in ('1', '1.0') else 'meters'}", cleaned)

    def _unit(m: re.Match[str]) -> str:
        num = m.group(1)
        key = (m.group(2) or m.group(3) or m.group(4) or m.group(5) or m.group(6)).lower()
        sing, plur = _UNIT_FORMS[key]
        tail = ' ' if m.group(6) else ''
        return f'{num} {sing if num in ("1", "1.0") else plur}{tail}'

    cleaned = _SPEECH_UNIT_RE.sub(_unit, cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned[:MAX_SPOKEN_CHARS]
