def check_command_semantics(user_text: str, control_label: str, control_interface: str) -> str:
    dest = is_destructive_request(user_text, control_label)
    if dest:
        return dest
    if is_question_or_negated_action(user_text):
        return 'question_or_negated'
    text = user_text.lower().strip()
    label = control_label.lower()
    if re.search(r'\bflap(?:s)?\b', text):
        after_flap = text.split('flap', 1)[-1] if 'flap' in text else ''
        mode_words = ('combat', 'copmbat', 'takeoff', 'auto', 'landing', 'approach', 'take-off')
        for mw in mode_words:
            if mw in after_flap and mw[:4] not in label:
                return 'flap_mode_mismatch'
    up_terms = ('up', 'raise', 'retract')
    down_terms = ('down', 'lower', 'extend')
    if (any(t in text for t in up_terms) and any(t in label for t in down_terms)) or \
       (any(t in text for t in down_terms) and any(t in label for t in up_terms)):
        return 'opposite_direction'
    return ''
