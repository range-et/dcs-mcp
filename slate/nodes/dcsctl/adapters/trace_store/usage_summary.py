def usage_summary(store: ChatStore) -> dict[str, Any]:
    _ensure_schema(store)
    with store.connect() as db:
        rows = db.execute('SELECT provider, model, prompt_tokens, completion_tokens, cost_usd, tier, route_reason, utterance_key FROM llm_usage').fetchall()
    buckets: dict[str, list[float]] = {k: [0, 0, 0, 0.0] for k in ('zero_llm', 'local_lfm', 'cloud_mini', 'frontier')}
    leaks: dict[tuple[str, str], list[float]] = {}
    for r in rows:
        t = str(r['tier'] or '') or classify_llm_tier(str(r['provider']), str(r['model']))
        b = buckets.get(t) or buckets['frontier']
        pt_i, ct_i = int(r['prompt_tokens'] or 0), int(r['completion_tokens'] or 0)
        u_f = float(r['cost_usd'] or 0.0)
        b[0] += 1
        b[1] += pt_i
        b[2] += ct_i
        b[3] += u_f
        if t in ('cloud_mini', 'frontier'):
            cur = leaks.setdefault(((str(r['utterance_key'] or '') or str(r['route_reason'] or '(untagged)')), str(r['route_reason'] or '')), [0, 0, 0.0])
            cur[0] += 1
            cur[1] += pt_i + ct_i
            cur[2] += u_f
    zero_c, lfm_c, mini_c, front_c = int(buckets['zero_llm'][0]), int(buckets['local_lfm'][0]), int(buckets['cloud_mini'][0]), int(buckets['frontier'][0])
    cloud_c = mini_c + front_c
    n = lfm_c + cloud_c
    all_turns = n + zero_c
    pt, ct = int(sum(v[1] for v in buckets.values())), int(sum(v[2] for v in buckets.values()))
    usd = round(sum(v[3] for v in buckets.values()), 6)
    offload_pct = round(100.0 * (zero_c + lfm_c) / all_turns, 1) if all_turns > 0 else 0.0
    top_leaks = [{'intent': k[0], 'reason': k[1], 'calls': int(v[0]), 'tokens': int(v[1]), 'cost_usd': round(v[2], 5)} for k, v in sorted(leaks.items(), key=lambda kv: (-kv[1][1], -kv[1][0]))[:8]]
    summary = 'LLM spend: $0.0000 (0 calls)' if all_turns == 0 else (f'LLM spend: ${usd:.4f} ({cloud_c} cloud / {lfm_c} local LFM / {zero_c} zero-LLM, {offload_pct:.0f}% free, {pt + ct} tokens)' if zero_c > 0 else f'LLM spend: ${usd:.4f} ({cloud_c} cloud / {lfm_c} local LFM calls, {pt + ct} tokens)')
    return {'total_calls': n, 'zero_llm_calls': zero_c, 'lfm_calls': lfm_c, 'cloud_calls': cloud_c, 'cloud_mini_calls': mini_c, 'frontier_calls': front_c, 'prompt_tokens': pt, 'completion_tokens': ct, 'local_tokens': int(buckets['local_lfm'][1] + buckets['local_lfm'][2]), 'cloud_mini_tokens': int(buckets['cloud_mini'][1] + buckets['cloud_mini'][2]), 'frontier_tokens': int(buckets['frontier'][1] + buckets['frontier'][2]), 'cloud_mini_cost_usd': round(buckets['cloud_mini'][3], 6), 'frontier_cost_usd': round(buckets['frontier'][3], 6), 'cost_usd': usd, 'offload_pct': offload_pct, 'top_cloud_intents': top_leaks, 'summary': summary}
