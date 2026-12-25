def is_destructive_request(user_text: str, control_label: str = "") -> str:
    combined = f'{user_text} {control_label}'.lower()
    tokens = (
        'eject', 'jettison', 'fuel shutoff', 'fuel shut off', 'fuel shut-off',
        'fuel cutoff', 'fuel cut off', 'fuel cut-off', 'engine shutoff',
        'engine shut off', 'engine shut-off', 'engine cutoff', 'engine cut off',
        'engine cut-off', 'fire ext', 'cutoff release', 'cut-off release'
    )
    for tok in tokens:
        if tok in combined:
            return 'destructive_command_blocked'
    return ''
