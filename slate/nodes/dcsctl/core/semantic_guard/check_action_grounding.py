def check_action_grounding(user_text: str, answer_text: str, acted: bool) -> str:
    if acted:
        return ''
    ans = ' '.join(answer_text.split()).lower()
    if not ans:
        return ''
    honest = ('no cockpit command', 'not confirmed', 'not sent', 'unable', 'cannot', "can't", 'use /commands', 'unavailable', 'not available', 'offline', 'not configured', 'clarification', 'please choose', 'blocked', 'enable cockpit')
    if any(h in ans for h in honest):
        return ''
    u_low = user_text.strip().lower()
    is_info_q = u_low.startswith(('how should ', 'how do ', 'how to ', 'is the ', 'is my ', 'are the ', 'are my ', 'are we ', 'am i ', 'what is ', 'what have ', 'what are ', 'what do ', 'what did ', 'what am ', "what's ", 'whats ', 'which ', 'who ', 'where ', 'have we ', 'have i ', 'do we ', 'do i ', 'did we ', 'did i ', 'should the ', 'should my ', 'why ', 'check my ', 'check the ', 'walk me ', 'explain ', 'tell me ')) or any(k in u_low for k in ('walk me through', 'checklist', 'procedure'))
    advisory = ('should be', 'can be', 'would be')
    explicit_claims = ('are now on', 'is now on', 'is now off', 'are now off', 'are off', 'is off', 'release stopped', 'countermeasures stopped', 'auto countermeasures off', 'master arm is off', 'is now in ', 'master arm is on', 'flaps fully extended', 'radar locked', 'turning master arm', 'initiating power-up', 'applying the command', "i'll apply the command", 'sequence complete')
    short_claims = ('done', 'completed', 'executed', 'confirmed', 'wilco')
    err = 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    first_line = answer_text.strip().lower().splitlines()[0].rstrip('.!').strip()
    if first_line in short_claims:
        return err
    for sent in re.split(r'[.!?]+', ans):
        s = sent.strip()
        if not s or any(a in s for a in advisory):
            continue
        engaged_claim = (not is_info_q) and (bool(re.search(r'\b(?:engaged|locked\s+(?:bandit|target|bogey|hostile|onto|on|up)|lock\s+acquired|radar\s+track\s+(?:stable|acquired|established)|(?:target|bandit|bogey)\s+locked)\b', s)) or any(c in s for c in explicit_claims))
        if engaged_claim or s in short_claims:
            return err
    return ''
