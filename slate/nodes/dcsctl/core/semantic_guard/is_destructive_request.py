def is_destructive_request(user_text: str, control_label: str = '') -> str:
    u = user_text.lower()
    lbl = control_label.lower()
    combined = f'{u} {lbl}'
    always_block = ('eject', 'jettison', 'fire ext', 'cutoff release', 'cut-off release')
    if any(tok in combined for tok in always_block):
        return 'destructive_command_blocked'
    u_check = re.sub(r'\bfuel\s+shut[\s-]*off\s+valve\b', 'fuel valve', u)
    qual = r'(?:(?:the|my|left|right|main|both|all|no\.?\s*[12]|#?[12])\s+)*'
    eng = r'engine(?!\s+(?:anti[\s-]*ice|bleed|heat|heater|de[\s-]*ice|deice|starter|crank|ignit\w*|instrument|gauge|light|lights|warning|test|bay|start\b))'
    user_cut = bool(re.search(rf'\b(?:(?:shut|cut)[\s-]*off\s+{qual}(?:fuel|{eng})|(?:fuel|{eng})\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|(?:kill|stop|shut\s*down|shutdown|turn\s+off|cut)\s+{qual}{eng}|{eng}\s+(?:shutdown|off))\b', u_check))
    if user_cut:
        return 'destructive_command_blocked'
    lbl_cut = bool(re.search(r'\b(?:fuel|engine)\s+(?:shut[\s-]*off|cut[\s-]*off|shut\s*down|shutdown|off)\b', lbl))
    is_fuel_valve_lbl = 'fuel' in lbl and 'valve' in lbl and 'shut' in lbl
    valve_open = is_fuel_valve_lbl and not re.search(r'\b(?:close|pull|cut|kill|stop|off\b(?!\s+valve)|shut\s*down|shutdown)\b', u) and (('cold start' in u) or (('valve' in u or 'fuel' in u) and bool(re.search(r'\b(?:open|on)\b', u))))
    if lbl_cut and not valve_open:
        return 'destructive_command_blocked'
    return ''
