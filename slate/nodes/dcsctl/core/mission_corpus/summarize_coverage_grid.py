def summarize_coverage_grid(cells: tuple[GridCell, ...]) -> dict[str, Any]:
    by_sim: dict[str, int] = {}
    by_cap: dict[str, int] = {}
    pruned_reasons: dict[str, int] = {}
    for c in cells:
        if c.applicable:
            by_sim[c.sim] = by_sim.get(c.sim, 0) + 1
            by_cap[c.capability] = by_cap.get(c.capability, 0) + 1
        else:
            pruned_reasons[c.prune_reason] = pruned_reasons.get(c.prune_reason, 0) + 1
    return {
        'total': len(cells),
        'applicable': sum(1 for c in cells if c.applicable),
        'pruned': sum(1 for c in cells if not c.applicable),
        'canonical_live': sum(1 for c in cells if c.canonical_live),
        'by_sim': by_sim,
        'by_capability': by_cap,
        'pruned_reasons': pruned_reasons
    }
