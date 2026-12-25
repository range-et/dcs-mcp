def sanitize_for_speech(text: str) -> str:
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("[Debug]")
    ]
    joined = " ".join(lines)
    cleaned = re.sub(r"[`*_#]+", "", joined)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:MAX_SPOKEN_CHARS]
