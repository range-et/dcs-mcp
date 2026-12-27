def is_question_or_negated_action(user_text: str) -> str:
    text = user_text.strip().lower().replace('\u2019', "'")
    if not text:
        return ''
    question_prefixes = ('what ', 'whats ', "what's ", 'which ', 'where ', 'how ', 'why ', 'are ', 'is ', 'am i ', 'did i ', 'have i ', 'do i ', 'does ', 'should i ', 'can i ', 'could i ', 'would ', 'explain ', 'walk me', 'help me', 'show me', 'list ', 'tell me', 'check ')
    if text.endswith('?') or any(text.startswith(p) for p in question_prefixes):
        return 'question'
    bare = text.rstrip('.! ')
    if bare in ('no', 'nope', 'stop', 'wait', 'hold') or text.startswith(('no ', 'no,', 'nope ', 'stop ', 'stop,')) or bool(re.search(r"\b(?:do\s+not|don'?t|dont|never|cancel|abort|negative|belay|disregard|hold\s+off)\b", text)):
        return 'negated'
    return ''
