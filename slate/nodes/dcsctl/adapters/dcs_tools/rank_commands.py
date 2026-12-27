def rank_commands(tools: list[Any], query: str) -> list[Any]:
    primary, expanded = expand_query_tokens(query)
    tokens = {t for t in expanded if len(t) >= 2}
    if not tokens:
        return list(tools)
    texts = [words(t.label + ' ' + t.category) for t in tools]
    hits = {tok: [any(w.startswith(tok) for w in ws) for ws in texts] for tok in tokens}
    n = len(tools)
    weight = {tok: math.log(1 + n / max(1, sum(flags))) * (2.5 if tok in primary else 1.0) for tok, flags in hits.items()}
    want_cb = bool(primary & {'cb', 'breaker', 'breakers', 'circuit'})
    want_emg = 'emergency' in primary
    scored: list[tuple[float, int]] = []
    for i, t in enumerate(tools):
        s = sum(weight[tok] for tok in tokens if hits[tok][i])
        if s <= 0:
            continue
        lbl_l = t.label.lower()
        low = lbl_l + ' ' + t.category.lower()
        if not want_cb and ('circuit breaker' in low or lbl_l.startswith('cb ') or ' cb ' in low):
            s *= 0.2
        if not want_emg and 'emergency' in lbl_l:
            s *= 0.4
        if ' else ' in lbl_l:
            s *= 0.75
        if getattr(t, 'interface', '') == 'fixed_step':
            s *= 0.85
        scored.append((s, i))
    return [tools[i] for _, i in sorted(scored, key=lambda p: (-p[0], p[1]))]
