def is_question_or_negated_action(user_text: str) -> str:
    text = user_text.strip().lower().replace('\u2019', "'")
    if not text:
        return ''
    clean_lead = re.sub(r'^(?:(?:hey\s+|ok(?:ay)?\s+)?joker[,!.\s]+|(?:try\s+again|one\s+more\s+time|come\s+on|again|please|ok(?:ay)?|now)[,!.\s]+)+', '', text)
    if '?' in clean_lead and not clean_lead.rstrip().endswith('?'):
        after_q = clean_lead.rsplit('?', 1)[1].strip()
        if after_q and not after_q.startswith(('what ', 'whats ', "what's ", 'which ', 'where ', 'how ', 'why ', 'are ', 'is ', 'am i ', 'did i ', 'have i ', 'do i ', 'does ', 'should i ', 'can i ', 'could i ', 'would ')):
            clean_lead = after_q
            text = after_q
    polite_m = re.search(r'(?:^|[,;]\s+)(?:can|could|would|will)\s+you(?:\s+(?:please\s+|mind\s+)?(.+?))?[?.! ]*$', clean_lead)
    polite_action = False
    if polite_m:
        tail = (polite_m.group(1) or '').strip()
        if re.match(r'^not\b', tail):
            return 'negated'
        info_only = bool(tail) and (tail.startswith(('tell ', 'explain ', 'show ', 'walk ', 'list ', 'hear', 'see ', 'read ', 'understand', 'help me understand', 'confirm if', 'let me know')) or (tail.startswith(('check ', 'check if ')) and not bool(re.search(r'\b(?:and|then)\b', tail))))
        polite_action = not info_only
    question_prefixes = ('what ', 'whats ', "what's ", 'which ', 'where ', 'how ', 'why ', 'are ', 'is ', 'am i ', 'did i ', 'have i ', 'do i ', 'does ', 'should i ', 'can i ', 'could i ', 'would ', 'explain ', 'walk me', 'help me', 'show me', 'list ', 'tell me', 'check ')
    if (not polite_action) and (text.endswith('?') or any(clean_lead.startswith(p) for p in question_prefixes)):
        return 'question'
    bare = text.rstrip('.! ')
    if bare in ('wait', 'hold') or bool(re.match(r'^(?:no|nope)\b', text)) or bool(re.search(r"\b(?:do\s+not|don'?t|dont|never|abort|negative|belay|disregard|hold\s+off|cancel\s+that|stop\s+that)\b", text)):
        return 'negated'
    chat_stripped = re.sub(r'^stop\s+(?:telling\s+me|talking|asking|lecturing|rambling|repeating|explaining|chatting|saying|interrupting|arguing|complaining|nagging)(?:[^,;.!?]*?[,;.!?]\s*|[^,;.!?]*?\s+and\s+|[^,;.!?]*?\s+(?=(?:lock|drop|fire|shoot|pop|deploy|extend|retract|lower|raise|turn|switch|set|enable|disable|arm|select|flares?|chaff)\b))(?=\S)', '', clean_lead)
    rest = ' '.join(re.sub(r'\b(?:stop\s+(?:the\s+)?(?:left\s+|right\s+)?(?:engines?|fuel|track(?:ing)?|jamm(?:ing|er))|cancel\s+(?:(?:the|my|our|that|this|current|dogfight|mrm)\s+)?(?:master\s+caution|caution|warning|override|(?:radar\s+|target\s+)?lock|target))\b', ' ', chat_stripped).split())
    if rest.rstrip('.! ,') == 'stop' or rest.startswith(('stop ', 'stop,')) or bool(re.search(r'(?:,\s*stop\b|\bcancel\b)', rest)):
        return 'negated'
    return ''
