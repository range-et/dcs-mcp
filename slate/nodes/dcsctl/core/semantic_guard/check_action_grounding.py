def check_action_grounding(user_text: str, answer_text: str, acted: bool) -> str:
    if acted:
        return ''
    ans = answer_text.strip().lower()
    if not ans:
        return ''
    honest = ('no cockpit command', 'not confirmed', 'not sent', 'unable', 'cannot', "can't", 'use /commands', 'unavailable', 'not available', 'offline', 'not configured', 'clarification', 'please choose', 'blocked', 'enable cockpit')
    if any(h in ans for h in honest):
        return ''
    u = user_text.strip().lower()
    advisory_ans = ('should be ', 'you should', 'you can ', 'to set ', 'to enable', 'to turn ')
    procedural_q = ('how do i', 'how to', 'how should', 'what should', 'what does ', 'what is ', 'what are ', 'what do ', 'why does ', 'why is ', 'workflow', 'keybind', 'binding', 'startup', 'procedure', 'setup', 'explain ')
    claims = ('engaged', 'are now on', 'is now on', 'is now off', 'are now off', 'is now in ', 'set to ', 'flaps fully extended', 'radar locked', 'turning master arm', 'initiating power-up', 'applying the command', "i'll apply the command", 'sequence complete', 'fuel shutoff', 'master arm is on')
    is_advisory = any(a in ans for a in advisory_ans) or any(p in u for p in procedural_q)
    if not is_advisory and any(c in ans for c in claims):
        return 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    non_cmd = ('?', 'how ', 'what ', 'why ', 'where ', 'which ', 'do not ', "don't ", 'dont ', 'never ', 'workflow', 'keybind', 'binding', 'startup', 'procedure')
    action_verbs = ('turn ', 'set ', 'extend ', 'retract ', 'lower ', 'raise ', 'deploy ', 'arm ', 'disarm ', 'switch ', 'toggle ', 'flip ', 'close ', 'open ', 'engage ', 'disengage ', 'lock ', 'fire ', 'select ', 'pull ')
    if u.startswith(action_verbs) and not any(t in u for t in non_cmd):
        return 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    return ''
