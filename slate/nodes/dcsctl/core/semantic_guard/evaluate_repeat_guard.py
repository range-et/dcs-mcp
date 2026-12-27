def evaluate_repeat_guard(
    user_text: str, control_label: str = "", control_value: Any = None
) -> tuple[str, str]:
    uk, ck, u = _classify_guarded_kind(user_text, control_label, control_value)
    if not uk and not ck:
        return 'none', ''
    if ck and user_text.strip() and uk != ck:
        return 'mismatch', 'weapon_release_blocked' if ck == 'weapon_release' else 'destructive_command_blocked'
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
        ok = len(re.findall(r'\bfire\s*(?:ext(?:inguisher)?|agent)\b|\b(?:(?:left|right|apu)\s+)?engine\s+fire\b|\bapu\s+fire\b', u)) >= 2
        cue = "Repeat call required: say 'fire ext, fire ext' to discharge."
    elif kind == 'engine_cutoff':
        ok = len(re.findall(r'\b(?:shut[\s-]*off|cut[\s-]*off|shut[\s-]*down|shutdown|kill|stop|cut|throttle\s+(?:to\s+)?off)\b', u)) >= 2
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
            ok = len(re.findall(r'\bguns\b', u)) >= 2 or len(re.findall(r'\b(?:fire|shoot|launch|release)\b', u)) >= 2
            cue = "Repeat call required: say 'fox 2, fox 2', 'fox 3, fox 3', or 'pickle, pickle' to release."
    return ('satisfied', '') if ok else ('repeat_required', cue)
