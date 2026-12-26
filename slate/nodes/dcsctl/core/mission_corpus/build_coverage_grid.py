def build_coverage_grid() -> tuple[GridCell, ...]:
    no_skip = {'cold_start': 'hot_spawn_only', 'carrier_ops': 'no_carrier_binds', 'engine_power': 'no_engine_assist_needed', 'nav_ils_tacan': 'no_nav_binds', 'aar_refuel': 'no_aar_in_sim'}
    profiles: list[tuple[Literal['dcs', 'bms', 'nuclear_option'], str, bool]] = [('dcs', ac, ac not in DUPLICATE_ARCHETYPES) for ac in DEFAULT_CORPUS_AIRCRAFT] + [('bms', 'F-16C_50', True), ('nuclear_option', 'Unified', True)]
    cells: list[GridCell] = []
    for sim, ac, is_canon in profiles:
        for cap in GRID_CAPABILITIES:
            if sim == 'dcs':
                r = _dcs_grid_reason(ac, cap)
            elif sim == 'bms':
                r = 'non_carrier_aircraft' if cap == 'carrier_ops' else ''
            else:
                r = no_skip.get(cap, '')
            ok = not r
            cells.append(GridCell(cell_id=f'{sim}:{ac}:{cap}', sim=sim, aircraft=ac, capability=cap, applicable=ok, prune_reason=r, situation=GRID_SITUATION_MAP[cap] if ok else '', voice_prompts=GRID_VOICE_PROMPTS[cap] if ok else (), canonical_live=is_canon and ok))
    return tuple(cells)
