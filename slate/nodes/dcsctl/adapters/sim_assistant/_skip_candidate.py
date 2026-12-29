def _skip_candidate(
    text: str,
    ac: str,
    lbl: str,
    iface: str,
    ask_jester: bool,
    air_brk: bool = False,
    brk_in: bool = False,
    phase: FlightPhase = "offline",
    under_threat: bool = False,
) -> bool:
    ll = lbl.lower()
    if (iface == 'bind' and ' else ' in ll) or (iface == 'set_state' and ('button' in ll or 'pushbutton' in ll)):
        return True
    if iface != 'bind' and ('gun trigger' in ll or 'weapon release' in ll):
        return True
    if iface == 'jester' and ask_jester:
        return True
    if is_mechanical_lock_mismatch(text, lbl, ac):
        return True
    if evaluate_repeat_guard(text, lbl)[0] == 'mismatch':
        return True
    if check_command_semantics(text, lbl, iface, None, ac) == 'opposite_direction':
        return True
    if phase != 'offline' and phase_control_relevance(phase, lbl, text, under_threat=under_threat) < 0:
        return True
    if air_brk and any(g in ll for g in ('wheel', 'park', 'antiskid', 'anti-skid', 'channel')):
        return True
    return bool(brk_in and 'on/off' not in ll and re.search(r'\b(?:off|retract|close|stow|in|decrease)\b', ll))
