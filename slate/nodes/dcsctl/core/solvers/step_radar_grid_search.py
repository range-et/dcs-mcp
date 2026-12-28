def step_radar_grid_search(
    radar_plan: dict[str, object],
    state: RadarGridState,
    *,
    locked: bool,
    has_aa_radar: bool = True,
) -> tuple[dict[str, object], RadarGridState]:
    if not has_aa_radar:
        nxt = state.model_copy(update={'exhausted': True, 'diagnosis': 'No A/A fire-control radar equipped; use optical gunsight.'})
        return ({'action': 'no_radar', 'diagnosis': nxt.diagnosis}, nxt)
    if locked:
        nxt = state.model_copy(update={'locked': True, 'diagnosis': 'Target locked.'})
        return ({'action': 'locked', 'diagnosis': nxt.diagnosis}, nxt)

    def _as_int(v: object, default: int) -> int:
        try:
            return int(float(str(v)))
        except (TypeError, ValueError):
            return default

    count = _as_int(radar_plan.get('count', 0), 0)
    if count <= 0:
        nxt = state.model_copy(update={'diagnosis': 'No airborne hostiles detected.'})
        return ({'action': 'search_sweep', 'diagnosis': nxt.diagnosis}, nxt)

    need_turn = str(radar_plan.get('need_turn', '') or '').strip()
    active = radar_plan.get('active')
    if need_turn and isinstance(active, dict):
        brg = float(_as_int(active.get('bearing_deg', 0), 0))
        nxt = state.model_copy(update={'diagnosis': need_turn})
        return ({'action': 'turn_to_gimbal', 'desired_heading_deg': brg, 'diagnosis': need_turn}, nxt)

    base_mode = str(radar_plan.get('recommended_mode', 'RWS') or 'RWS')
    base_rng = _as_int(radar_plan.get('recommended_range_nm', 40), 40)
    base_ep = _as_int(radar_plan.get('elev_pulses', 0), 0)
    modes = (base_mode, 'TWS' if base_mode == 'RWS' else 'RWS')
    cells = [(m, base_rng, max(-4, min(4, base_ep + d))) for m in modes for d in (0, 1, -1, 2, -2)]
    tried = set(state.tried_cells)
    chosen = None if state.attempt >= 12 else next(((m, r, ep) for m, r, ep in cells if f'{m}:{r}:{ep}' not in tried), None)

    if chosen is None:
        nxt = state.model_copy(update={'exhausted': True, 'diagnosis': f'Grid exhausted ({len(tried)} cells tried) without lock; verify radar emit/gimbal.'})
        return ({'action': 'exhausted', 'diagnosis': nxt.diagnosis}, nxt)

    cm, cr, cep = chosen
    cid = f'{cm}:{cr}:{cep}'
    nxt = RadarGridState(
        target_index=state.target_index,
        attempt=state.attempt + 1,
        tried_cells=(*state.tried_cells, cid),
        current_mode=cm,
        current_range_nm=cr,
        current_elev_offset=cep,
        locked=False,
        exhausted=False,
        diagnosis=f'Try {cid} (attempt {state.attempt + 1})'
    )
    return ({'action': 'try_cell', 'mode': cm, 'range_nm': cr, 'elev_pulses': cep, 'cell': cid, 'attempt': nxt.attempt}, nxt)
