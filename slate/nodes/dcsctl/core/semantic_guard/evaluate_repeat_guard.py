def evaluate_repeat_guard(user_text: str, control_label: str = '', control_value: Any = None) -> tuple[str, str]:
    uk, ck, u = _classify_guarded_kind(user_text, control_label, control_value)
    if not uk and not ck:
        return 'none', ''
    lbl_l = control_label.lower().strip()
    arm_ok = uk == 'weapon_release' and 'master arm' in lbl_l and 'safe' not in lbl_l and 'off' not in lbl_l
    fox_sel_ok = arm_ok or (uk == 'weapon_release' and bool(re.search(r'\bfox[123]\b', u)) and bool(re.search(r'\b(?:select|selector|mode|sidewinder|amraam|sparrow|phoenix|aim)\b', lbl_l)))
    fuel_ok = uk == 'engine_cutoff' and any(w in lbl_l for w in ('fuel', 'throttle', 'engine', 'tank', 'mixture'))
    if (ck and user_text.strip() and uk != ck) or (lbl_l and uk and not ck and not fox_sel_ok and not fuel_ok):
        return 'mismatch', 'weapon_release_blocked' if (ck == 'weapon_release' or (not ck and uk == 'weapon_release')) else 'destructive_command_blocked'
    kind = ck or uk
    ok = False
    cue = ''
    if kind == 'eject':
        ok = max(len(re.findall(r'\beject\b', u)), len(re.findall(r'\bbail\s*out\b', u))) >= 3
        cue = "Repeat call required: say 'eject, eject, eject' to eject."
    elif kind == 'jettison':
        ok = len(re.findall(r'\bjettison\b', u)) >= 2
        cue = "Repeat call required: say 'jettison, jettison' to jettison."
    elif kind == 'fire_ext':
        fe_ext = re.findall(r'\bfire\s*(?:ext(?:inguisher)?|agent)\b', u)
        fe_eng = re.findall(r'\b(?:(?:left|right|apu)\s+)?engine\s+fire\b|\bapu\s+fire\b', u)
        ok = len(fe_ext) >= 2 or len(fe_eng) >= 2
        cue = "Repeat call required: say 'fire ext, fire ext' to discharge."
    elif kind == 'engine_cutoff':
        cuts = [re.sub(r'[\s-]+', '_', m.group(0)) for m in re.finditer(r'\b(?:fuel\s+master\s+off|engine\s+feed\s+off|toggle\s+engine|dump\s+fuel|fuel\s+dump|throttle\s+(?:to\s+)?off|shut[\s-]*off|cut[\s-]*off|shut[\s-]*down|shutdown|kill|stop|cut)\b', u)]
        ok = any(cuts.count(tok) >= 2 for tok in set(cuts))
        cue = "Repeat call required: say 'cut engine, cut engine' or 'fuel cutoff, fuel cutoff' to shut down."
    else:
        fox = re.findall(r'\b(fox[123])\b', u)
        brev = re.findall(r'\b(rifle|magnum|bruiser|pickle)\b', u)
        if fox:
            ok = any(fox.count(tok) >= 2 for tok in set(fox))
            tag = f'fox {fox[0][-1]}'
            cue = f"Repeat call required: say '{tag}, {tag}' to fire."
        elif brev:
            ok = any(brev.count(tok) >= 2 for tok in set(brev))
            cue = f"Repeat call required: say '{brev[0]}, {brev[0]}' to release."
        else:
            verbs = re.findall(r'\b(fire|shoot|launch|release|drop)\b', u)
            ok = len(re.findall(r'\bguns\b', u)) >= 2 or any(verbs.count(tok) >= 2 for tok in set(verbs))
            cue = "Repeat call required: say 'fox 2, fox 2', 'fox 3, fox 3', or 'pickle, pickle' to release."
    return ('satisfied', '') if ok else ('repeat_required', cue)
