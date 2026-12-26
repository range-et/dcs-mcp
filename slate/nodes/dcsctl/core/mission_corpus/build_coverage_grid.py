def build_coverage_grid() -> tuple[GridCell, ...]:
    cells: list[GridCell] = []
    for ac in DEFAULT_CORPUS_AIRCRAFT:
        is_canon = ac not in DUPLICATE_ARCHETYPES
        for cap in GRID_CAPABILITIES:
            r = _dcs_grid_reason(ac, cap)
            ok = not r
            cells.append(GridCell(
                cell_id=f'dcs:{ac}:{cap}',
                sim='dcs',
                aircraft=ac,
                capability=cap,
                applicable=ok,
                prune_reason=r,
                situation=GRID_SITUATION_MAP[cap] if ok else '',
                voice_prompts=GRID_VOICE_PROMPTS[cap] if ok else (),
                canonical_live=is_canon and ok
            ))
    for cap in GRID_CAPABILITIES:
        r = 'non_carrier_aircraft' if cap == 'carrier_ops' else ''
        ok = not r
        cells.append(GridCell(
            cell_id=f'bms:F-16C_50:{cap}',
            sim='bms',
            aircraft='F-16C_50',
            capability=cap,
            applicable=ok,
            prune_reason=r,
            situation=GRID_SITUATION_MAP[cap] if ok else '',
            voice_prompts=GRID_VOICE_PROMPTS[cap] if ok else (),
            canonical_live=ok
        ))
    no_skip = {
        'cold_start': 'hot_spawn_only',
        'carrier_ops': 'no_carrier_binds',
        'engine_power': 'no_engine_assist_needed',
        'nav_ils_tacan': 'no_nav_binds',
        'aar_refuel': 'no_aar_in_sim'
    }
    for cap in GRID_CAPABILITIES:
        r = no_skip.get(cap, '')
        ok = not r
        cells.append(GridCell(
            cell_id=f'nuclear_option:Unified:{cap}',
            sim='nuclear_option',
            aircraft='Unified',
            capability=cap,
            applicable=ok,
            prune_reason=r,
            situation=GRID_SITUATION_MAP[cap] if ok else '',
            voice_prompts=GRID_VOICE_PROMPTS[cap] if ok else (),
            canonical_live=ok
        ))
    return tuple(cells)
