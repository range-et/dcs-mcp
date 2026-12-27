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
            sit = ''
            prompts: tuple[str, ...] = ()
            if ok:
                if cap == 'auto_cms_rwr' and sim == 'dcs' and ac not in BVR_CAPABLE:
                    sit = 'guns_dogfight'
                elif cap == 'safety_guard' and sim == 'dcs' and ac in UNARMED_AIRCRAFT:
                    sit = 'free_flight'
                else:
                    sit = GRID_SITUATION_MAP[cap]
                if sim == 'bms':
                    prompts = BMS_GRID_PROMPTS[cap]
                elif sim == 'nuclear_option':
                    prompts = NO_GRID_PROMPTS[cap]
                elif cap == 'takeoff_land' and ac in P51:
                    prompts = ('Hey Joker, gear down and flaps down', 'Hey Joker, turn on navigation lights')
                elif cap == 'bvr_radar' and ac in FC3:
                    prompts = ('Hey Joker, lock him up', 'Hey Joker, check my missiles')
                else:
                    prompts = GRID_VOICE_PROMPTS[cap]
            cells.append(GridCell(cell_id=f'{sim}:{ac}:{cap}', sim=sim, aircraft=ac, capability=cap, applicable=ok, prune_reason=r, situation=sit, voice_prompts=prompts, canonical_live=is_canon and ok))
    return tuple(cells)
