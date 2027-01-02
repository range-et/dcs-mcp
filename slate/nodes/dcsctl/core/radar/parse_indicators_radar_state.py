def parse_indicators_radar_state(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not text.strip():
        return out
    kv, tid_tgts = _parse_indicator_kv(text)
    op, rm = kv.get('Radar_operating_condition', '').upper(), kv.get('Radar_mode', '').upper()
    if op in ('OPR', 'STBY', 'OFF'):
        out['power'], out['radar_page_visible'] = op.lower(), True
    if rm:
        out['mode'], out['radar_page_visible'] = rm, True
    if rm in ('STT', 'PDSTT', 'PSTT') or 'STT' in kv.get('Range_caret_line2', '').upper():
        out['locked'] = True
    if 'GOSTT' in kv.get('HUD_AA_TD_box_GO_STT_cue', '').upper():
        out['go_stt'] = True
    rscale = kv.get('RadarRange_VS_scaleMax') or kv.get('Range_Scale_Value_Outlined') or kv.get('Range_Scale_Value', '')
    if rscale.isdigit() and int(rscale) in (5, 10, 20, 25, 40, 50, 80, 100, 160, 200, 400):
        out['range_scale_nm'], out['radar_page_visible'] = int(rscale), True
    ma = (kv.get('Master_Arm_Status') or kv.get('HUD_Window3_Arm_Status', '')).upper()
    if ma in ('ARM', 'SAFE', 'SIM', 'OFF'):
        out['master_arm'] = ma
    cw = (kv.get('Current_AA_Weapon') or kv.get('AA_Weapon_type', '')).upper()
    if cw:
        c0 = cw.split()[0]
        for toks, wpn in ((('GUN',), 'GUN'), (('120', 'AB', 'AC'), 'AIM-120'), (('7M', '7F', '7P', '7E', 'AIM7', 'SPARROW'), 'AIM-7'), (('9M', '9X', '9L', '9P', 'AIM9', 'SIDEWINDER'), 'AIM-9')):
            if any((c0 == t if t in ('AB', 'AC') else t in cw) for t in toks):
                out['active_weapon'] = wpn
                break
    for k, fld, is_rng in (('STT_RNG_Val', 'locked_range_nm', True), ('STT_RMAX_Val', 'locked_rmax_nm', False), ('HMD_IN_AA_TD_ALTITUDE', 'locked_alt_ft', None)):
        try:
            fv = float((kv.get(k, '').split() or [''])[0])
        except ValueError:
            continue
        if is_rng is True and fv > 200.0:
            out[fld], out['locked'] = round(fv / 6076.12, 1), True
        elif is_rng is True and 0.05 < fv < 99.0:
            out[fld], out['locked'] = round(fv, 1), True
        elif is_rng is False and 0.05 < fv < 200.0:
            out[fld] = round(fv, 1)
        elif is_rng is None and fv > 1.0:
            out[fld] = round(fv)
    if kv.get('HMD_IN_AA_Aim9Locked', '').startswith('1') or kv.get('HMD_IN_WINDOW_8_TARGET_DESIGNATED', '').startswith('1'):
        out['locked'] = True
    if 'active_weapon' not in out:
        for key, wpn in (('HMD_IN_FCR_AA_AIM120_ACT', 'AIM-120'), ('HMD_IN_AIM7_SEEKER_SHOW', 'AIM-7'), ('HMD_IN_AA_Aim9Locked', 'AIM-9')):
            if kv.get(key, '').startswith('1'):
                out['active_weapon'] = wpn
                break
    _parse_fcr_tid_indicators(kv, tid_tgts, out)
    return out
