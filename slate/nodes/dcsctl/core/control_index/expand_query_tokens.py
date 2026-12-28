def expand_query_tokens(query: str) -> tuple[set[str], set[str]]:
    q_norm = query.lower()
    q_norm = re.sub(r'\bair[\s-]+to[\s-]+ground\b|\ba[-/]g\b', ' ag ', q_norm)
    q_norm = re.sub(r'\bair[\s-]+to[\s-]+air\b|\ba[-/]a\b', ' aa ', q_norm)
    q_norm = re.sub(r'\ba/p\b', ' ap ', q_norm)
    q_norm = re.sub(r'\bltd/r\b', ' ltdr ', q_norm)
    q_norm = re.sub(r'\btail[\s-]*hook\b', ' hook ', q_norm)
    q_norm = re.sub(r'\bfox[\s-]*([123])\b', r'fox\1', q_norm)
    primary = {t for t in re.findall(r'[a-z0-9]+', q_norm) if t not in QUERY_STOP_WORDS}
    seed = set(primary) | {t[:-1] for t in primary if len(t) > 3 and t.endswith('s')}
    if 'lock' in seed and (seed & {'brake', 'drop', 'release'}):
        primary.discard('brake')
        primary.add('break')
        seed.discard('brake')
        seed.add('break')
    expanded = set(seed)
    for group in QUERY_SYNONYM_GROUPS:
        if seed & group:
            expanded |= group
    return (primary, expanded)
