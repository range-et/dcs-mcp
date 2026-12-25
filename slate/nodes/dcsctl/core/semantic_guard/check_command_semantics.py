def check_command_semantics(user_text: str, control_label: str, control_interface: str, control_value: Any = None) -> str:
    dest = is_destructive_request(user_text, control_label, control_value)
    if dest:
        return dest
    if is_question_or_negated_action(user_text):
        return 'question_or_negated'
    text = user_text.lower().strip()
    label = control_label.lower()
    up_terms = ('up', 'raise', 'retract')
    down_terms = ('down', 'lower', 'extend')
    flap_match = re.search(r'\bflap(?:s)?\b', text)
    if flap_match:
        after_flap = text[flap_match.end():]
        is_retract = any(t in text for t in up_terms)
        for mode in ('combat', 'copmbat', 'takeoff', 'auto', 'landing', 'approach', 'take-off'):
            if (mode in after_flap or (not is_retract and re.search(rf'\b{mode}\s+flap(?:s)?\b', text))) and mode[:4] not in label:
                return 'flap_mode_mismatch'
    if (any(t in text for t in up_terms) and any(t in label for t in down_terms)) or \
       (any(t in text for t in down_terms) and any(t in label for t in up_terms)):
        return 'opposite_direction'
    return ''
