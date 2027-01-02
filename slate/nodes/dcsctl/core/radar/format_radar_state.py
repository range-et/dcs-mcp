def format_radar_state(state: RadarState) -> str:
    parts: list[str] = []
    if state.power != 'unknown':
        parts.append(state.power.upper())
    if state.mode:
        if state.range_scale_nm:
            parts.append(f'mode {state.mode} ({state.range_scale_nm} NM)')
        else:
            parts.append(f'mode {state.mode}')
    elif state.range_scale_nm:
        parts.append(f'range {state.range_scale_nm} NM')
    if state.elev_deg is not None:
        parts.append(f'elev {state.elev_deg:+.1f} deg')
    elif state.elev_band_ft is not None:
        parts.append(f'scan {state.elev_band_ft[0]}-{state.elev_band_ft[1]} ft')
    if state.locked:
        lbl = ('TWS SOFT TRACK (GO STT)' if state.go_stt and not state.shoot_cue else 'LOCKED') + (' SHOOT' if state.shoot_cue else '')
        det = [p for p in (f'{state.locked_range_nm:.1f} NM' if state.locked_range_nm is not None else '', f'RMAX {state.locked_rmax_nm:.1f} NM' if state.locked_rmax_nm is not None else '', f'{state.locked_alt_ft} ft' if state.locked_alt_ft is not None else '') if p]
        if det:
            lbl += f" ({', '.join(det)})"
        parts.append(lbl)
    elif state.track_count > 0:
        parts.append(f'tracking {state.track_count}')
    elif parts:
        parts.append('NO LOCK')
    if state.active_weapon:
        parts.append(f'wpn {state.active_weapon}')
    if state.master_mode:
        parts.append(f'Mode {state.master_mode}')
    if state.master_arm:
        parts.append(f'Master Arm {state.master_arm}')
    if state.hmd_on is not None:
        parts.append('HMD ON' if state.hmd_on else 'HMD OFF')
    if not parts:
        return ''
    return 'Radar state: ' + ', '.join(parts) + '.'
