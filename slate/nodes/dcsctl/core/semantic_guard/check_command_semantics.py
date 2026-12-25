def check_command_semantics(user_text: str, control_label: str, control_interface: str, control_value: Any = None) -> str:
    dest = is_destructive_request(user_text, control_label, control_value)
    if dest:
        return dest
    if is_question_or_negated_action(user_text):
        return 'question_or_negated'
    text = user_text.lower().strip()
    label = control_label.lower()
    up_re = r'\b(?:up|raise|raised|retract|retracted)\b'
    down_re = r'\b(?:down|lower|lowered|extend|extended)\b'
    flap_match = re.search(r'\bflap(?:s)?\b', text)
    if flap_match:
        for mode in ('combat', 'copmbat', 'takeoff', 'auto', 'landing', 'approach', 'take-off'):
            if re.search(rf'\b{mode}\b', text) and mode[:4] not in label:
                return 'flap_mode_mismatch'
        if 'half' in label and re.search(up_re, text):
            return 'flap_mode_mismatch'
    if (re.search(up_re, text) and re.search(down_re, label)) or (re.search(down_re, text) and re.search(up_re, label)):
        return 'opposite_direction'
    return ''
