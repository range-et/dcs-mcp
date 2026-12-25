def is_destructive_request(user_text: str, control_label: str = "") -> str:
    u = user_text.lower()
    combined = f'{user_text} {control_label}'.lower()
    always_block = ('eject', 'jettison', 'fire ext', 'cutoff release', 'cut-off release')
    if any(tok in combined for tok in always_block):
        return 'destructive_command_blocked'
    opening = bool(re.search(r'\b(on|open)\b', u)) and 'pull ' not in u
    if opening:
        return ''
    has_target = 'fuel' in combined or 'engine' in combined
    has_cut = any(tok in u for tok in ('shutoff', 'shut off', 'shut-off', 'cutoff', 'cut off', 'cut-off'))
    if has_target and has_cut:
        return 'destructive_command_blocked'
    return ''
