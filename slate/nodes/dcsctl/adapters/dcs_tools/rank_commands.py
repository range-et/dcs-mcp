def rank_commands(tools: list[Any], query: str) -> list[Any]:
    _primary, expanded = expand_query_tokens(query)
    tokens = {t for t in expanded if len(t) >= 2}
    if not tokens:
        return list(tools)
    texts = [words(t.label + ' ' + t.category) for t in tools]
    hits = {
        tok: [any(w.startswith(tok) for w in ws) for ws in texts]
        for tok in tokens
    }
    n = len(tools)
    weight = {
        tok: math.log(1 + n / max(1, sum(flags)))
        for tok, flags in hits.items()
    }
    scored = [
        (sum(weight[tok] for tok in tokens if hits[tok][i]), i)
        for i in range(n)
    ]
    return [
        tools[i]
        for score, i in sorted(scored, key=lambda p: (-p[0], p[1]))
        if score > 0
    ]
