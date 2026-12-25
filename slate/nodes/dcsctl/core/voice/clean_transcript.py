def clean_transcript(text: str) -> str:
    """Normalize speech-to-text output for Joker chat submission."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    if not collapsed or collapsed.lower() in _SILENCE_TOKENS:
        return ""
    return collapsed[:8000]
