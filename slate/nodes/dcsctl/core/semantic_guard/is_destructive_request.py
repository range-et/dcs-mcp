def is_destructive_request(user_text: str, control_label: str = '', control_value: Any = None) -> str:
    u = user_text.lower()
    lbl = control_label.lower()
    combined = f'{u} {lbl}'
    ej_u = bool(re.search(r'\beject(?:ing|ion)?\b|\bbail\s*out\b', u)) and 'safety' not in u and 'arm ejection' not in u
    ej_l = bool(re.search(r'\beject(?:ion)?\b', lbl)) and not any(s in lbl for s in ('safety', 'arm ejection', 'safe/armed'))
    fire_ext = bool(re.search(r'\bfire\b[^\n]*\b(?:ext(?:inguisher)?|agent)\b|\b(?:(?:left|right|apu)\s+)?engine\s+fire\b|\bapu\s+fire\b', combined))
    bms_jett = bool(re.search(r'\bcmds\s*:\s*jett\b', lbl))
    hard_stops = ('jettison', 'cutoff release', 'cut-off release', 'throttle - off', 'throttle off', 'idle cutoff', 'idle cut-off')
    if ej_u or ej_l or fire_ext or bms_jett or (any(tok in combined for tok in hard_stops) and 'stow' not in lbl):
        return 'destructive_command_blocked'
    is_zero = control_value in (0, 0.0, '0', False)
    is_one = control_value in (1, 1.0, '1', True)
    is_valve_open = 'fuel' in lbl and 'valve' in lbl and 'shut' in lbl and control_value is not None and not is_zero
    if ('engine feed' in lbl and is_zero) or ('fuel master' in combined and (is_one or bool(re.search(r'\b(?:off|cut|shut)\b', combined)))):
        return 'destructive_command_blocked'
    lbl_cut = bool(re.search(r'\b(?:fuel|engine|throttle)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown)\b|\bthrottle\s*-\s*off\b', lbl))
    if lbl_cut and not is_valve_open:
        return 'destructive_command_blocked'
    eng = r'engine(?!\s+(?:anti[\s-]*ice|bleed|starter|crank|gen(?:erator)?|start\b))'
    fuel = r'fuel(?!\s+(?:boost|pump|transfer))'
    user_cut = bool(re.search(rf'\b(?:(?:shut|cut)[\s-]*off\s+(?:the\s+)?(?:left\s+|right\s+)?(?:{fuel}|{eng})|(?:{fuel}|{eng})\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|(?:kill|stop|cut|shut\s*down|shutdown)\s+(?:the\s+)?(?:left\s+|right\s+)?(?:{fuel}|{eng})|throttle\s+(?:to\s+)?(?:off|cut[\s-]*off|idle\s+cut[\s-]*off)|cut\s+(?:the\s+)?throttle)\b', u))
    if user_cut and not is_valve_open:
        return 'destructive_command_blocked'
    return ''
