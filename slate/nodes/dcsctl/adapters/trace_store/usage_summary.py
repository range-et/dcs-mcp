def usage_summary(store: ChatStore) -> dict[str, Any]:
    _ensure_schema(store)
    with store.connect() as db:
        row = db.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN provider='lfm' THEN 1 ELSE 0 END), 0) AS lfm, "
            "COALESCE(SUM(CASE WHEN provider!='lfm' THEN 1 ELSE 0 END), 0) AS cloud, "
            "COALESCE(SUM(prompt_tokens), 0) AS pt, COALESCE(SUM(completion_tokens), 0) AS ct, "
            "COALESCE(SUM(cost_usd), 0.0) AS usd FROM llm_usage"
        ).fetchone()
    n = int(row['n'])
    lfm = int(row['lfm'])
    cloud = int(row['cloud'])
    pt = int(row['pt'])
    ct = int(row['ct'])
    usd = round(float(row['usd']), 6)
    summary = (
        'LLM spend: $0.0000 (0 calls)'
        if n == 0
        else f'LLM spend: ${usd:.4f} ({cloud} cloud / {lfm} local LFM calls, {pt + ct} tokens)'
    )
    return {
        'total_calls': n,
        'lfm_calls': lfm,
        'cloud_calls': cloud,
        'prompt_tokens': pt,
        'completion_tokens': ct,
        'cost_usd': usd,
        'summary': summary
    }
