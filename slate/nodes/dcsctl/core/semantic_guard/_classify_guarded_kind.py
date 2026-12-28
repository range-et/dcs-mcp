def _classify_guarded_kind(user_text: str, control_label: str = '', control_value: Any = None) -> tuple[str, str, str]:
    u = user_text.lower().strip()
    u = re.sub(r'\bfox[\s-]*(?:one|1)\b', 'fox1', u)
    u = re.sub(r'\bfox[\s-]*(?:two|to|too|2)\b', 'fox2', u)
    u = re.sub(r'\bfox[\s-]*(?:three|3)\b', 'fox3', u)
    lbl = control_label.lower().strip()
    is_zero = control_value in (0, 0.0, '0', False)
    stow_safe = ('stow' in lbl and 'pull' not in lbl and 'release' not in lbl) or ('stow' in lbl and is_zero)
    is_valve_open = 'fuel' in lbl and 'valve' in lbl and 'shut' in lbl and control_value is not None and not is_zero
    wpn_lbl = bool(re.search(r'\b(?:wpn\s*rel|weapons?:?\s*release|weapon\s*fire|store\s*release|bomb\s+(?:\w+\s+)?release|release\s*bomb|gun\s*fire|fire\s*gun|fire\s*cannon|fire\s*missile|gun\s*trigger|camera/gun\s*trigger|second\s*trigger\s*detent|trigger\s+second\s+detent|gun-rocket\s*trigger|simpickle|simtrigger|missile\s*launch|launch\s*missile|pickle)\b|\bwpn\b[^\n]*\blaunch\b', lbl)) or lbl in ('fire', 'trigger')
    ck = ''
    if re.search(r'\beject(?:ion)?\b|\bbail\s*out\b', lbl) and not any(s in lbl for s in ('safety', 'arm ejection', 'safe/armed')):
        ck = 'eject'
    elif not stow_safe and (bool(re.search(r'\bjettison\b|\bjett\b|\bsimewsjett\b|\bsimemergencyjettison\b|\bemergency\s+(?:stores\s+)?release\b', lbl))):
        ck = 'jettison'
    elif re.search(r'\bfire\b[^\n]*\b(?:ext(?:inguisher)?|agent)\b', lbl):
        ck = 'fire_ext'
    elif is_destructive_request('', lbl, control_value):
        ck = 'engine_cutoff'
    elif wpn_lbl and 'first detent' not in lbl and 'safety' not in lbl:
        ck = 'weapon_release'
    ord_pat = r'(?:missiles?|weapons?|rockets?|bombs?|ordnance|guns?|cannons?|mavericks?|harms?|harpoons?|amraams?|sidewinders?|sparrows?|phoenix(?:es)?|torpedo(?:es)?|nukes?|jdams?|vikhrs?|shrikes?|aim-?\d+s?|gbu-?\d+s?|agm-?\d+s?|mk-?\d+s?)'
    qty = r'(?:the\s+|an?\s+|my\s+|two\s+|three\s+|four\s+|\d+\s+)?'
    u_words = ' '.join(re.sub(r'[^a-z\s]+', ' ', u).split())
    wpn_u = bool(re.search(rf'\b(?:fox[123]|rifle|magnum|bruiser|pickle)\b|\bguns\b[^\n]*\bguns\b|\b(?:fire|shoot|launch|release|drop)\s+{qty}{ord_pat}\b', u)) or u_words in ('fire', 'fire fire', 'shoot', 'shoot shoot', 'weapon release', 'weapon release weapon release')
    u_fire_test = bool(re.search(r'\b(?:test|check|warning|warn|light|lamp|detect)\b', u)) and not re.search(r'\b(?:ext(?:inguisher)?|agent|discharge)\b', u)
    u_fire = bool(re.search(r'\bfire\b[^\n]*\b(?:ext(?:inguisher)?|agent)\b', u)) or (not u_fire_test and bool(re.search(r'\b(?:(?:left|right|apu)\s+)?engine\s+fire\b|\bapu\s+fire\b', u)))
    uk = ''
    if re.search(r'\beject(?:ing|ion)?\b|\bbail\s*out\b', u) and 'safety' not in u and 'arm ejection' not in u:
        uk = 'eject'
    elif re.search(r'\bjettison\b', u):
        uk = 'jettison'
    elif u_fire:
        uk = 'fire_ext'
    elif is_destructive_request(u, '', control_value) and not is_valve_open:
        uk = 'engine_cutoff'
    elif wpn_u:
        uk = 'weapon_release'
    return (uk, ck, u)
