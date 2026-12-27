def is_destructive_request(user_text: str, control_label: str = '', control_value: Any = None) -> str:
    u, lbl = user_text.lower(), control_label.lower()
    combined = f'{u} {lbl}'
    is_zero = control_value in (0, 0.0, '0', False)
    is_one = control_value in (1, 1.0, '1', True)
    stow_safe = 'stow' in lbl and (is_zero or ('pull' not in lbl and 'release' not in lbl))
    ej_u = bool(re.search(r'\beject(?:ing|ion)?\b|\bbail\s*out\b', u)) and 'safety' not in u and 'arm ejection' not in u
    ej_l = bool(re.search(r'\beject(?:ion)?\b|\bbail\s*out\b', lbl)) and not any(s in lbl for s in ('safety', 'arm ejection', 'safe/armed'))
    fire_t = bool(re.search(r'\b(?:test|check|warning|warn|light|lamp|detect)\b', combined)) and not re.search(r'\b(?:ext(?:inguisher)?|agent|discharge)\b', combined)
    fire_ext = bool(re.search(r'\bfire\b[^\n]*\b(?:ext(?:inguisher)?|agent)\b', combined)) or (not fire_t and bool(re.search(r'\b(?:(?:left|right|apu)\s+)?engine\s+fire\b|\bapu\s+fire\b', combined)))
    bms_jett = not stow_safe and bool(re.search(r'\bjett\b|\bsimewsjett\b|\bsimemergencyjettison\b|\bemergency\s+(?:stores\s+)?release\b', lbl))
    hard_stops = ('jettison', 'cutoff release', 'cut-off release', 'throttle - off', 'throttle off', 'throttle position lock - off', 'idle cutoff', 'idle cut-off', 'toggle engine', 'dump fuel', 'fuel dump', 'fueldump', 'simfueldump', 'simtogglemasterfuel', 'simthrottleidledetent')
    if ej_u or ej_l or fire_ext or bms_jett or (not stow_safe and any(t in combined for t in hard_stops)):
        return 'destructive_command_blocked'
    if ('engine feed' in lbl and is_zero) or ('fuel master' in combined and (is_one or bool(re.search(r'\b(?:off|cut|shut)\b', combined)))):
        return 'destructive_command_blocked'
    is_valve_open = 'fuel' in lbl and 'valve' in lbl and 'shut' in lbl and control_value is not None and not is_zero
    lbl_cut = bool(re.search(r'\b(?:fuel|engine|throttle)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown)\b|\bthrottle\s*(?:\([^)]+\)\s*)?-\s*(?:cut[\s-]*)?off\b|\bengines?\s+(?:(?:left|right)\s+)?stop\b|\bfuel\s*:\s*master\b|\bidle\s*/\s*off\b|\bidle\s+cut[\s-]*off\b(?!\s*/)|\b(?:engine|eng)\s+feed\b[^\n]*\b(?:off|cut|shut)\b(?!\s*/)|\bsimengfeedoff\b', lbl)) or ('engine feed' in u and bool(re.search(r'\b(?:off|cut|shut)\b', u)))
    if lbl_cut and not is_valve_open:
        return 'destructive_command_blocked'
    eng = r'engine(?!\s+(?:anti[\s-]*ice|bleed|starter|crank|gen(?:erator)?|start\b))'
    fuel = r'fuel(?!\s+(?:boost|pump|transfer))'
    user_cut = bool(re.search(rf'\b(?:(?:shut|cut)[\s-]*off\s+(?:the\s+)?(?:left\s+|right\s+)?(?:{fuel}|{eng})|(?:{fuel}|{eng})\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|(?:kill|stop|cut|shut\s*down|shutdown)\s+(?:the\s+)?(?:left\s+|right\s+)?(?:{fuel}|{eng})|throttle\s+(?:to\s+)?(?:off|cut[\s-]*off|idle\s+cut[\s-]*off)|cut\s+(?:the\s+)?throttle)\b', u))
    if user_cut and not is_valve_open:
        return 'destructive_command_blocked'
    return ''
