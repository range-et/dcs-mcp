def search_entries(entries: tuple[ControlEntry, ...] | list[ControlEntry], query: str, limit: int = 25, only_bound: bool = False) -> list[ControlEntry]:
    # Filter items
    items = [e for e in entries if (bool(e.bindings) if only_bound else True)]

    # Clamp limit
    lim = max(1, limit)

    # Handle empty query
    if not query.strip():
        return items[:lim]

    # Expand query tokens
    primary, expanded = expand_query_tokens(query)

    # Handle empty tokens
    if not primary and not expanded:
        return items[:lim]

    # Score and filter
    scored = []
    for e in items:
        s = e.score(primary, expanded)
        if s > 0.0:
            scored.append((s, e))

    # Sort by (-score, unavailable, len(label), label.lower())
    scored.sort(key=lambda x: (-x[0], bool(x[1].unavailable), len(x[1].label), x[1].label.lower()))

    # Return top lim items
    return [e for _, e in scored[:lim]]
