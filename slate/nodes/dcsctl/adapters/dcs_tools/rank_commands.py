def rank_commands(tools: list[Any], query: str) -> list[Any]:
    cleaned_q = _FILLER_RE.sub(' ', query).strip() or query
    primary, expanded = expand_query_tokens(cleaned_q)
    prim = {t[:-1] if len(t) > 3 and t.endswith('s') else t for t in primary}
    tokens = {t[:-1] if len(t) > 3 and t.endswith('s') else t for t in expanded if len(t) >= 2} or set(primary)
    if not tokens:
        return list(tools)
    q_low = cleaned_q.lower()
    q_raw = set(re.findall(r'[a-z0-9]+', q_low))
    if re.search(r'\block(?:\s+\w+){0,2}\s+up\b', q_low) and not (q_raw & _UP_KEEP):
        q_raw.discard('up')
        prim.discard('up')
        tokens.discard('up')
    lbl_ws = [words(t.label) for t in tools]
    cat_ws = [words(t.category) for t in tools]
    n = len(tools)
    lh = {tok: [any(w.startswith(tok) for w in ws) for ws in lbl_ws] for tok in tokens}
    ch = {tok: [any(w.startswith(tok) for w in ws) for ws in cat_ws] for tok in tokens}
    weight = {tok: math.log(1 + n / max(1, sum(lh[tok][j] or ch[tok][j] for j in range(n)))) * (2.5 if tok in prim else 1.0) for tok in tokens}
    hornet = any('gun trigger - second detent' in t.label.lower() for t in tools)
    scored: list[tuple[float, int]] = []
    for i, t in enumerate(tools):
        s = sum(weight[tok] * (1.0 if lh[tok][i] else 0.35) for tok in tokens if lh[tok][i] or ch[tok][i])
        if s <= 0:
            continue
        s *= _rank_tool_multiplier(t, q_raw, primary, hornet)
        scored.append((s, i))
    return [tools[i] for _, i in sorted(scored, key=lambda p: (-p[0], p[1]))]
