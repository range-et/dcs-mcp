def _classify_guarded_kind(
    user_text: str, control_label: str = "", control_value: Any = None
) -> tuple[str, str, str]:
    u = user_text.lower().strip()
    u = re.sub(r'\bfox[\s-]*(?:one|1)\b', 'fox1', u)
    u = re.sub(r'\bfox[\s-]*(?:two|to|too|2)\b', 'fox2', u)
    u = re.sub(r'\bfox[\s-]*(?:three|3)\b', 'fox3', u)
    lbl = control_label.lower().strip()
    is_zero = control_value in (0, 0.0, '0', False)
    is_valve_open = 'fuel' in lbl and 'valve' in lbl and 'shut' in lbl and control_value is not None and not is_zero
    wpn_lbl = bool(re.search(r'\b(?:wpn\s*rel|weapon\s*release|weapon\s*fire|store\s*release|bomb\s*release|gun\s*fire|fire\s*gun|fire\s*cannon|gun\s*trigger|camera/gun\s*trigger|second\s*trigger\s*detent|gun-rocket\s*trigger|simpickle|simtrigger|missile\s*launch|launch\s*missile)\b', lbl)) or lbl in ('fire', 'trigger', 'pickle')
    ck = ''
    if re.search(r'\beject(?:ion)?\b', lbl) and not any(s in lbl for s in ('safety', 'arm ejection', 'safe/armed')):
        ck = 'eject'
    elif (re.search(r'\bjettison\b', lbl) and 'stow' not in lbl) or bool(re.search(r'\bcmds\s*:\s*jett\b', lbl)):
        ck = 'jettison'
    elif re.search(r'\bfire\b[^\n]*\b(?:ext(?:inguisher)?|agent)\b', lbl):
        ck = 'fire_ext'
    elif is_destructive_request('', lbl, control_value):
        ck = 'engine_cutoff'
    elif wpn_lbl and 'first detent' not in lbl and 'safety' not in lbl:
        ck = 'weapon_release'
    wpn_u = bool(re.search(r'\b(?:fox[123]|rifle|magnum|bruiser|pickle)\b|\bguns\b[^\n]*\bguns\b|\b(?:fire|shoot|launch|release)\s+(?:the\s+|a\s+|my\s+)?(?:missile|missiles|weapon|weapons|rocket|rockets|bomb|bombs|ordnance|gun|guns|cannon|maverick|harm|harpoon|amraam|sidewinder|sparrow|phoenix|torpedo|nuke)\b', u)) or re.sub(r'[^a-z\s]+', ' ', u).strip() in ('fire', 'fire fire', 'shoot', 'shoot shoot', 'weapon release', 'weapon release weapon release')
    uk = ''
    if re.search(r'\beject(?:ing|ion)?\b|\bbail\s*out\b', u) and 'safety' not in u and 'arm ejection' not in u:
        uk = 'eject'
    elif re.search(r'\bjettison\b', u):
        uk = 'jettison'
    elif re.search(r'\bfire\b[^\n]*\b(?:ext(?:inguisher)?|agent)\b|\b(?:(?:left|right|apu)\s+)?engine\s+fire\b|\bapu\s+fire\b', u):
        uk = 'fire_ext'
    elif is_destructive_request(u, '', control_value) and not is_valve_open:
        uk = 'engine_cutoff'
    elif wpn_u:
        uk = 'weapon_release'
    return (uk, ck, u)
