def clean_transcript(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip()
    if not collapsed or collapsed.lower() in _SILENCE_TOKENS:
        return ""
    if not collapsed.strip(" \t\r\n.,!?;:-~"):
        return ""
    return collapsed[:8000]
