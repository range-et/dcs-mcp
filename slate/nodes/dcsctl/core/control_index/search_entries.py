def search_entries(
    entries: tuple[ControlEntry, ...] | list[ControlEntry],
    query: str,
    limit: int = 25,
    only_bound: bool = False,
) -> list[ControlEntry]:
    items = [e for e in entries if (bool(e.bindings) if only_bound else True)]
    lim = max(1, limit)
    q_low = ' '.join(query.lower().split())
    if not q_low:
        return items[:lim]
    primary, expanded = expand_query_tokens(query)
    if not primary and not expanded:
        return items[:lim]
    scored = []
    for e in items:
        s = e.score(primary, expanded)
        if s > 0.0:
            scored.append((e, s))
    scored.sort(
        key=lambda x: (
            ' '.join(x[0].label.lower().split()) != q_low,
            -x[1],
            bool(x[0].unavailable),
            len(x[0].label),
            x[0].label.lower(),
        )
    )
    return [e for e, _ in scored[:lim]]
