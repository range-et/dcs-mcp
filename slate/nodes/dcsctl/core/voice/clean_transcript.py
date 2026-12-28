def clean_transcript(text: str) -> str:
    collapsed = re.sub(r'\s+', ' ', text).strip()
    if not collapsed or collapsed.lower() in _SILENCE_TOKENS:
        return ''
    for pat, rep in _VOICE_FIXES:
        collapsed = re.sub(pat, rep, collapsed, flags=re.IGNORECASE)
    return collapsed[:8000]
