def is_destructive_request(user_text: str, control_label: str = '', control_value: Any = None) -> str:
    u = user_text.lower()
    lbl = control_label.lower()
    combined = f'{u} {lbl}'
    always_block = ('eject', 'jettison', 'fire ext', 'cutoff release', 'cut-off release')
    if any(tok in combined for tok in always_block):
        return 'destructive_command_blocked'
    has_close_valve = bool(re.search(r'\b(?:close|pull|shut|cut|turn\s+off)\s+(?:the\s+)?(?:fuel\s+)?(?:shut[\s-]*off\s+)?valve\b|\bvalve\s+(?:to\s+|fully\s+)?(?:off|closed|shut)\b|\b(?:pull|close)\b[^,;]*\bfuel\b|\b(?:close|shut|pull)\s+(?:it|that|them)\b', u))
    open_valve = not has_close_valve and bool(re.search(r'\b(?:open|turn\s+on|set\s+on|switch\s+on)\s+(?:the\s+)?(?:p-51d\s+)?(?:fuel\s+)?(?:shut[\s-]*off\s+)?valve\b|\b(?:fuel\s+)?(?:shut[\s-]*off\s+)?valve\s+(?:to\s+|fully\s+|all\s+the\s+way\s+)?(?:on|open)\b', u))
    u_check = re.sub(r'\bfuel\s+shut[\s-]*off\s+valve\b', 'fuel valve', u) if open_valve else u
    qual = r'(?:(?:the|my|left|right|main|both|all|no\.?\s*[12]|#?[12])\s+)*'
    eng = r'engine(?!\s+(?:anti[\s-]*ice|bleed|heat|heater|de[\s-]*ice|deice|starter|crank|ignit\w*|gen(?:erator)?|instrument|gauge|indicator|light|lights|warning|test|bay|start\b))'
    fuel = r'fuel(?!\s+(?:boost|pump|transfer|gauge|indicator|probe|heater|heat|light|lights|warning|test))'
    user_cut = bool(re.search(rf'\b(?:(?:shut|cut)[\s-]*off\s+{qual}(?:{fuel}|{eng})|(?:{fuel}|{eng})\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|(?:kill|stop|shut\s*down|shutdown|turn\s+off|cut)\s+{qual}{eng}|{eng}\s+(?:shutdown|off))\b', u_check))
    if user_cut:
        return 'destructive_command_blocked'
    lbl_feed_master = any(tok in lbl for tok in ('engine feed', 'fuel master'))
    moving_to_off = bool(re.search(r'\bto\s+(?:the\s+|its\s+)?off\b', u))
    moving_to_safe = bool(re.search(r'\bto\s+(?:the\s+|its\s+)?(?:normal|norm|on|open)\b', u))
    off_action = bool(re.search(r'\b(?:shut[\s-]*off|cut[\s-]*off|turn\s+off|pull|close|off)\b', u))
    if lbl_feed_master and (moving_to_off or (off_action and not moving_to_safe)):
        return 'destructive_command_blocked'
    lbl_cut = bool(re.search(r'\b(?:fuel|engine)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown|off)\b', lbl))
    is_fuel_valve_lbl = 'fuel' in lbl and 'valve' in lbl and 'shut' in lbl
    val_closes = control_value in (0, 0.0, '0', False)
    cold_start_open = is_fuel_valve_lbl and ('cold start' in u) and not has_close_valve and control_value in (1, 1.0, '1', True)
    valve_allowed = is_fuel_valve_lbl and not val_closes and (open_valve or cold_start_open)
    if lbl_cut and not valve_allowed:
        return 'destructive_command_blocked'
    return ''
