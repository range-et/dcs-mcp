def check_action_grounding(user_text: str, answer_text: str, acted: bool) -> str:
    if acted:
        return ''
    ans = ' '.join(answer_text.split()).lower()
    if not ans:
        return ''
    honest = ('no cockpit command', 'not confirmed', 'not sent', 'unable', 'cannot', "can't", 'use /commands', 'unavailable', 'not available', 'offline', 'not configured', 'clarification', 'please choose', 'blocked', 'enable cockpit')
    if any(h in ans for h in honest):
        return ''
    explicit_claims = ('engaged', 'are now on', 'is now on', 'is now off', 'are now off', 'is now in ', 'flaps fully extended', 'radar locked', 'turning master arm', 'initiating power-up', 'applying the command', "i'll apply the command", 'sequence complete')
    short_claims = ('done', 'completed', 'executed', 'confirmed', 'roger', 'wilco')
    if any(c in ans for c in explicit_claims) or ans.rstrip('.!') in short_claims:
        return 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    return ''
