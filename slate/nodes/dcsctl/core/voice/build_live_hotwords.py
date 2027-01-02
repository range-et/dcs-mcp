def build_live_hotwords(aircraft: str, airfields: tuple[str, ...] = (), callsigns: tuple[str, ...] = (), stores: tuple[str, ...] = (), gaze_names: tuple[str, ...] = (), max_words: int = 40) -> tuple[str, ...]:  # noqa: PLR0913, PLR0917
    if max_words <= 0:
        return ()
    seen: set[str] = set()
    out: list[str] = []
    candidates = [
        "Joker",
        aircraft,
        *gaze_names,
        *callsigns,
        *airfields,
        *stores,
        *CORE_AVIATION_HOTWORDS,
    ]
    for raw in candidates:
        cleaned = " ".join(raw.replace("_", " ").split()).strip(".,!?;:|")
        if len(cleaned) < 2:
            continue
        cleaned = cleaned[:48]
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
            if len(out) >= max_words:
                break
    return tuple(out)
