def find_workflow_spec(query: str, aircraft: str = "") -> WorkflowSpec | None:
    cleaned = query.strip().lower()
    candidates = list_workflow_specs(aircraft)
    if not cleaned or not candidates:
        return None
    norm_id = re.sub(r'[^a-z0-9]+', '_', cleaned).strip('_')
    best = next((w for w in candidates if w.workflow_id == norm_id), None)
    if best is None:
        stop_words = {'a', 'an', 'the', 'on', 'to', 'for', 'in', 'of', 'with', 'how', 'do', 'i', 'me', 'help', 'workflow', 'procedure', 'sequence'}
        primary = {t for t in re.findall(r'[a-z0-9]+', cleaned) if t not in stop_words and len(t) > 1}
        if not primary:
            return None
        syn = {
            'enemy': ('radar', 'lock', 'combat', 'attack', 'target'),
            'bandit': ('radar', 'lock', 'combat', 'attack'),
            'hostile': ('radar', 'lock', 'combat'),
            'lock': ('radar', 'lock', 'acm', 'bvr', 'attack'),
            'unlock': ('radar', 'lock', 'acm'),
            'bore': ('radar', 'lock', 'acm'),
            'gun': ('radar', 'lock', 'acm', 'dogfight'),
            'guns': ('radar', 'lock', 'acm', 'dogfight'),
            'dgft': ('radar', 'lock', 'acm', 'dogfight'),
            'bvr': ('radar', 'lock', 'bvr'),
            'dogfight': ('radar', 'lock', 'acm', 'attack'),
            'startup': ('cold', 'start', 'startup'),
            'start': ('cold', 'start', 'startup'),
            'cold': ('cold', 'start'),
            'catapult': ('carrier', 'launch', 'catapult'),
            'carrier': ('carrier', 'launch'),
            'salute': ('carrier', 'launch'),
            'land': ('landing', 'approach', 'recovery'),
            'landing': ('landing', 'approach', 'recovery'),
            'trap': ('landing', 'carrier', 'case1'),
            'takeoff': ('takeoff', 'launch', 'departure'),
            'waypoint': ('waypoint', 'navigation', 'route'),
            'nav': ('waypoint', 'navigation', 'ils', 'tacan'),
            'power': ('engine', 'power', 'rpm', 'wep'),
            'rpm': ('engine', 'power', 'rpm'),
            'radiator': ('engine', 'power', 'radiator'),
            'cruise': ('engine', 'power', 'cruise'),
            'bomb': ('ground', 'ag', 'bomb', 'ccip'),
            'rocket': ('ground', 'ag', 'rocket'),
            'ground': ('ground', 'ag', 'ccip'),
            'refuel': ('aar', 'refuel', 'tanker'),
            'tanker': ('aar', 'refuel', 'tanker'),
            'eject': ('emergency', 'eject', 'bailout')
        }
        expanded = set(primary)
        for tok in list(primary):
            for k, vals in syn.items():
                if tok.startswith(k) or k.startswith(tok):
                    expanded.update(vals)
        best_score, best_cand = max(((w.score(primary, expanded), w) for w in candidates), key=lambda p: p[0])
        best = best_cand if best_score > 0.0 else None
    if best is not None and best.workflow_id == 'cold_start' and aircraft.strip().lower() in {'f-86f_fc', 'f-86_fc', 'f-86', 'f86', 'sabre', 'mig-15bis_fc', 'mig-15', 'mig15'}:
        adapted = tuple(s.model_copy(update={'instruction': s.instruction.replace('both engines stabilize', 'the engine stabilizes'), 'telemetry_checks': tuple(c for c in s.telemetry_checks if 'RPM.right' not in c)}) for s in best.steps)
        best = best.model_copy(update={'steps': adapted})
    return best
