def record_llm_usage(
    store: ChatStore,
    provider: str,
    model: str,
    usage: dict[str, Any] | None = None,
) -> None:
    max_i64 = (1 << 63) - 1
    u = usage if isinstance(usage, dict) else {}
    raw_pt = u.get('prompt_tokens')
    pt = min(max(0, int(raw_pt)), max_i64) if isinstance(raw_pt, (int, float)) and not isinstance(raw_pt, bool) and math.isfinite(float(raw_pt)) else 0
    raw_ct = u.get('completion_tokens')
    ct = min(max(0, int(raw_ct)), max_i64) if isinstance(raw_ct, (int, float)) and not isinstance(raw_ct, bool) and math.isfinite(float(raw_ct)) else 0
    raw_cost = u.get('cost')
    if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool) and math.isfinite(float(raw_cost)):
        cost = max(0.0, float(raw_cost))
    elif provider == 'lfm' or model == 'openrouter/free' or model.endswith(':free'):
        cost = 0.0
    else:
        cost = (pt * 0.4 + ct * 1.6) / 1_000_000.0
    try:
        _ensure_schema(store)
        with store.connect() as db:
            db.execute(
                'INSERT INTO llm_usage(provider, model, prompt_tokens, completion_tokens, cost_usd, created) VALUES(?,?,?,?,?,?)',
                (provider[:32], model[:120], pt, ct, cost, time.time())
            )
    except (OSError, sqlite3.Error, OverflowError, ValueError):
        return
