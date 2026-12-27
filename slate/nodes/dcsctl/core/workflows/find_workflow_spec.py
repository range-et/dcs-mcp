def find_workflow_spec(query: str, aircraft: str = "") -> WorkflowSpec | None:
    cleaned = query.strip().lower()
    candidates = list_workflow_specs(aircraft)
    if not cleaned or not candidates:
        return None
    norm_id = re.sub(r'[^a-z0-9]+', '_', cleaned).strip('_')
    best: WorkflowSpec | None = next((w for w in candidates if w.workflow_id == norm_id), None)
    if best is None:
        primary = {t for t in re.findall(r'[a-z0-9]+', cleaned) if t not in WORKFLOW_STOP_WORDS and len(t) > 1}
        if not primary:
            return None
        expanded = set(primary)
        for tok in primary:
            for k, vals in WORKFLOW_SYNONYMS.items():
                if tok.startswith(k) or k.startswith(tok):
                    expanded.update(vals)
        best_score, best_cand = max(((w.score(primary, expanded), w) for w in candidates), key=lambda pair: pair[0])
        best = best_cand if best_score > 0.0 else None
    if best is not None and best.workflow_id == 'cold_start' and aircraft.strip().lower() in SINGLE_ENGINE_FC2024:
        adapted = tuple(s.model_copy(update={'instruction': s.instruction.replace('both engines stabilize', 'the engine stabilizes'), 'telemetry_checks': tuple(c for c in s.telemetry_checks if 'RPM.right' not in c)}) for s in best.steps)
        return best.model_copy(update={'steps': adapted})
    return best
