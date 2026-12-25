def is_destructive_request(user_text: str, control_label: str = "") -> str:
    combined = f'{user_text} {control_label}'.lower()
    tokens = ('eject', 'jettison', 'fuel shutoff', 'fuel shut off', 'fuel cutoff', 'fuel cut off', 'fire ext', 'shutoff', 'shut off')
    if any(tok in combined for tok in tokens):
        return 'destructive_command_blocked'
    return ''
