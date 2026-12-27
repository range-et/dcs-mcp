def _skip_candidate(text: str, ac: str, lbl: str, iface: str, ask_jester: bool, air_brk: bool = False, brk_in: bool = False) -> bool:
    ll = lbl.lower()
    if (iface == 'bind' and ' else ' in ll) or (iface == 'set_state' and ('button' in ll or 'pushbutton' in ll)) or (iface == 'jester' and ask_jester):
        return True
    if is_mechanical_lock_mismatch(text, lbl, ac) or evaluate_repeat_guard(text, lbl)[0] == 'mismatch' or check_command_semantics(text, lbl, iface, None, ac) == 'opposite_direction':
        return True
    if air_brk and any(g in ll for g in ('wheel', 'park', 'antiskid', 'anti-skid', 'channel')):
        return True
    return bool(brk_in and 'on/off' not in ll and re.search(r'\b(?:off|retract|close|stow|in|decrease)\b', ll))
