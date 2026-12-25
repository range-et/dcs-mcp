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
    verbs_all = '|'.join(v.strip() for v in action_verbs)
    verbs_no_set_to = '|'.join(v.strip() if v != 'set ' else r'set(?!\s+to\b)' for v in action_verbs)
    u_sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', u) if s.strip()]
    sep_all = rf'(?:[?.!;,]\s*|\b(?:and|then)\s+)(?:please\s+)?(?:{verbs_all})\b'
    sep_q = rf'(?:;\s*|\bthen\s+)(?:please\s+)?(?:{verbs_all})\b|(?:,\s*|\band\s+)(?:please\s+)?(?:{verbs_no_set_to})\b'
    is_single_q = u.startswith(('are ', 'is ')) and len(u_sents) == 1 and '?' not in u[:-1]
    pure_status_q = (is_single_q and not re.search(sep_q, u)) or (u.startswith('check my ') and len(u_sents) == 1 and not re.search(sep_all, u))
    if pure_status_q:
        return ''
    u_core = re.sub(r'^(?:please|kindly|could you|can you|would you)\s+', '', u)
    advisory_ans = ('should be ', 'you should', 'you can ', 'to set ', 'to enable', 'to turn ', 'do you want', 'would you like', 'shall i ')
    modal_q = ('should ', 'shall ', 'would ', 'could ', 'can ', 'do you ', 'which ', 'what ')
    pure_q_prefixes = ('how do i', 'how to', 'how should', 'what should', 'what does ', 'what is ', 'what are ', 'what do ', 'why does ', 'why is ', 'explain ')
    explain_kw = ('explain ', 'what does ', ' means')
    procedural_kw = ('workflow', 'keybind', 'binding', 'startup', 'procedure', 'setup')
    claims = ('engaged', 'are now on', 'is now on', 'is now off', 'are now off', 'is now in ', 'set to ', 'flaps fully extended', 'radar locked', 'turning master arm', 'initiating power-up', 'applying the command', "i'll apply the command", 'sequence complete', 'fuel shutoff', 'master arm is on')
    short_claims = ('done', 'completed', 'executed', 'confirmed', 'roger', 'wilco', 'gear down', 'gear up', 'flaps down', 'flaps up')
    starts_action = u_core.startswith(action_verbs)
    sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', ans) if s.strip()]
    adv_flags = [any(a in s for a in advisory_ans) or (s.endswith('?') and (s.startswith(modal_q) or not any(c in s for c in claims))) for s in sents]
    has_unadvised_claim = any((any(c in s for c in claims) or s.rstrip('.!') in short_claims) and not adv for s, adv in zip(sents, adv_flags, strict=True))
    all_clarify_q = bool(sents) and all(s.endswith('?') and adv for s, adv in zip(sents, adv_flags, strict=True))
    user_is_proc = not starts_action and (u_core.startswith(pure_q_prefixes) or any(e in u for e in explain_kw) or any(p in u for p in procedural_kw))
    neg_only = ('do not ', "don't ", 'dont ', 'never ')
    ungrounded_imp = starts_action and not u.endswith('?') and not all_clarify_q and not any(t in u for t in neg_only)
    if (not user_is_proc and has_unadvised_claim) or ungrounded_imp:
        return 'No cockpit command was sent (the model did not execute an installed control). Use /commands or /<control> directly, or enable cloud fallback.'
    return ''
