def is_question_or_negated_action(user_text: str) -> str:
    text = user_text.strip().lower().replace('\u2019', "'")
    if not text:
        return ''
    question_prefixes = ('what ', 'whats ', "what's ", 'which ', 'where ', 'how ', 'why ', 'are ', 'is ', 'am i ', 'did i ', 'have i ', 'do i ', 'does ', 'should i ', 'can i ', 'could i ', 'would ', 'explain ', 'walk me', 'help me', 'show me', 'list ', 'tell me', 'check ')
    if text.endswith('?') or any(text.startswith(p) for p in question_prefixes):
        return 'question'
    bare = text.rstrip('.! ')
    if bare in ('wait', 'hold') or bool(re.match(r'^(?:no|nope)\b', text)) or bool(re.search(r"\b(?:do\s+not|don'?t|dont|never|abort|negative|belay|disregard|hold\s+off|cancel\s+that|stop\s+that)\b", text)):
        return 'negated'
    valid_stop = bool(re.search(r'\bstop\s+(?:the\s+)?(?:left\s+)?(?:right\s+)?(?:engines?|fuel|track(?:ing)?)\b', text))
    valid_cancel = bool(re.search(r'\bcancel\s+(?:master\s+caution|caution|warning|override|lock|target)\b', text))
    if (not valid_stop and (bare == 'stop' or text.startswith(('stop ', 'stop,')))):
        return 'negated'
    if (not valid_cancel and bool(re.search(r'\bcancel\b', text))):
        return 'negated'
    return ''
