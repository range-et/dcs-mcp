def record_llm_usage(
    store: ChatStore,
    provider: str,
    model: str,
    usage: dict[str, Any] | None = None,
    *,
    route_reason: str = "",
    local_mode: str = "",
    aircraft: str = "",
    sim: str = "",
    utterance: str = "",
    escalated: bool = False,
) -> None:
    max_tok = 1_000_000_000
    u = usage if isinstance(usage, dict) else {}
    raw_pt = u.get('prompt_tokens')
    pt = min(max(0, int(raw_pt)), max_tok) if isinstance(raw_pt, (int, float)) and not isinstance(raw_pt, bool) and math.isfinite(float(raw_pt)) else 0
    raw_ct = u.get('completion_tokens')
    ct = min(max(0, int(raw_ct)), max_tok) if isinstance(raw_ct, (int, float)) and not isinstance(raw_ct, bool) and math.isfinite(float(raw_ct)) else 0
    tier = classify_llm_tier(provider, model)
    ml = model.strip().lower()
    raw_cost = u.get('cost')
    if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool) and math.isfinite(float(raw_cost)):
        cost = max(0.0, float(raw_cost))
    elif tier in ('zero_llm', 'local_lfm') or ml == 'openrouter/free' or ml.endswith(':free'):
        cost = 0.0
    else:
        cost = (pt * 0.4 + ct * 1.6) / 1_000_000.0
    ukey = ' '.join(redact_secrets(utterance).lower().split())[:64]
    try:
        _ensure_schema(store)
        with store.connect() as db:
            db.execute(
                'INSERT INTO llm_usage(provider, model, prompt_tokens, completion_tokens, cost_usd, created, tier, route_reason, local_mode, aircraft, sim, utterance_key, escalated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (provider[:32], model[:120], pt, ct, cost, time.time(), tier, route_reason[:48], local_mode[:24], aircraft[:48], sim[:24], ukey, 1 if escalated else 0)
            )
            db.execute('DELETE FROM llm_usage WHERE seq NOT IN (SELECT seq FROM llm_usage ORDER BY seq DESC LIMIT 5000)')
    except (OSError, sqlite3.Error, OverflowError, ValueError):
        return
