def set_hotwords(self, words: Sequence[str]) -> None:
    seen: set[str] = set()
    cleaned: list[str] = []
    for w in words:
        s = w.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            cleaned.append(s)
    with self._lock:
        self._hotwords = tuple(cleaned)
