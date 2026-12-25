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
    action_verbs = ('turn ', 'set ', 'extend ', 'retract ', 'lower ', 'raise ', 'deploy ', 'arm ', 'disarm ', 'switch ', 'toggle ', 'flip ', 'close ', 'open ', 'engage ', 'disengage ', 'lock ', 'fire ', 'select ', 'pull ')
    advisory_ans = ('should be ', 'you should', 'you can ', 'to set ', 'to enable', 'to turn ')
    pure_q_prefixes = ('how do i', 'how to', 'how should', 'what should', 'what does ', 'what is ', 'what are ', 'what do ', 'why does ', 'why is ', 'explain ')
    explain_kw = ('explain ', 'what does ', ' means')
    procedural_kw = ('workflow', 'keybind', 'binding', 'startup', 'procedure')
    claims = ('engaged', 'are now on', 'is now on', 'is now off', 'are now off', 'is now in ', 'set to ', 'flaps fully extended', 'radar locked', 'turning master arm', 'initiating power-up', 'applying the command', "i'll apply the command", 'sequence complete', 'fuel shutoff', 'master arm is on')
    starts_action = u.startswith(action_verbs)
    is_advisory = any(a in ans for a in advisory_ans) or (not starts_action and (u.startswith(pure_q_prefixes) or any(e in u for e in explain_kw) or any(p in u for p in procedural_kw)))
    if not is_advisory and any(c in ans for c in claims):
        return 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    neg_or_proc = ('do not ', "don't ", 'dont ', 'never ', 'workflow', 'keybind', 'binding', 'startup', 'procedure')
    if starts_action and not u.endswith('?') and not any(t in u for t in neg_or_proc):
        return 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    return ''
