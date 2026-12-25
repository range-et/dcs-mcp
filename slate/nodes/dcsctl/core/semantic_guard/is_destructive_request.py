def is_destructive_request(user_text: str, control_label: str = '') -> str:
    u = user_text.lower()
    lbl = control_label.lower()
    combined = f'{u} {lbl}'
    always_block = ('eject', 'jettison', 'fire ext', 'cutoff release', 'cut-off release')
    if any(tok in combined for tok in always_block):
        return 'destructive_command_blocked'
    user_cut = bool(re.search(
        r'\b(?:(?:shut|cut)[\s-]*off\s+(?:the\s+)?(?:fuel|engine)|'
        r'(?:fuel|engine)\s+(?:flow\s+)?(?:shut|cut)[\s-]*off|'
        r'(?:kill|stop|shut\s*down|shutdown|turn\s+off|cut)\s+(?:the\s+)?engine|'
        r'engine\s+(?:shutdown|off))\b', u))
    lbl_cut = any(tok in lbl for tok in ('fuel shutoff', 'fuel shut-off', 'fuel cutoff', 'fuel cut-off', 'engine shutdown', 'engine off'))
    valve_open = (
        ('fuel' in u) and ('valve' in combined) and
        bool(re.search(r'\b(?:open|on)\b', u)) and
        not re.search(r'\b(?:close|pull|cut|kill|stop|shut\s*down|shutdown)\b', u) and
        not re.search(r'\b(?:shut|cut)[\s-]*off\s+(?:the\s+)?(?:fuel|engine)\b', u)
    )
    if valve_open:
        return ''
    if user_cut or lbl_cut:
        return 'destructive_command_blocked'
    return ''
