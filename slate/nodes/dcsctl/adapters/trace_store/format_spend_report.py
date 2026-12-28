def format_spend_report(store: ChatStore) -> str:
    u = usage_summary(store)
    lines = [
        str(u['summary']),
        f"  Zero-LLM fast-path: {u['zero_llm_calls']} turns (0 tok, $0.0000)",
        f"  Local LFM:          {u['lfm_calls']} calls ({u['local_tokens']} tok, $0.0000)",
        f"  Cloud Mini:         {u['cloud_mini_calls']} calls ({u['cloud_mini_tokens']} tok, ${u['cloud_mini_cost_usd']:.4f})",
        f"  Frontier:           {u['frontier_calls']} calls ({u['frontier_tokens']} tok, ${u['frontier_cost_usd']:.4f})",
        f"  Local/Free offload: {u['offload_pct']:.1f}% of turns",
    ]
    leaks = u.get('top_cloud_intents', [])
    if isinstance(leaks, list) and leaks:
        lines.append('Top cloud-leaking intents (lift candidates):')
        for item in leaks[:5]:
            lines.append(
                f"  - {item['calls']}x '{item['intent']}' "
                f"({item['tokens']} tok, ${item['cost_usd']:.4f}) "
                f"[{item['reason'] or 'cloud'}]"
            )
    return '\n'.join(lines)
