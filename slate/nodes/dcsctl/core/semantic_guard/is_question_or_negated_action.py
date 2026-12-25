def is_question_or_negated_action(user_text: str) -> str:
    text = user_text.strip().lower()
    if text.endswith('?'):
        return 'question'
    question_prefixes = ('what ', 'whats ', "what's ", 'which ', 'where ', 'how ', 'why ', 'are my ', 'is my ', 'do i have ', 'explain ', 'walk me', 'help me', 'show me', 'list ', 'tell me')
    if any(text.startswith(p) for p in question_prefixes):
        return 'question'
    negated_patterns = ('do not ', "don't ", 'dont ', 'never ', 'cancel ')
    if any(p in text for p in negated_patterns):
        return 'negated'
    return ''
