def check_command_semantics(user_text: str, control_label: str, control_interface: str, control_value: Any = None) -> str:
    dest = is_destructive_request(user_text, control_label, control_value)
    if dest:
        return dest
    if is_question_or_negated_action(user_text):
        return 'question_or_negated'
    text = user_text.lower().strip()
    label = control_label.lower()
    up_cmd = r'\b(?:up|rais(?:e|ing)|retract(?:ing)?)\b|\b(?:to\s+(?:the\s+)?|gear\s+|flaps?\s+|it\s+)(?:raised|retracted)\b'
    down_cmd = r'\b(?:down|lower(?:ing)?|extend(?:ing)?)\b|\b(?:to\s+(?:the\s+)?|gear\s+|flaps?\s+|it\s+)(?:lowered|extended)\b'
    up_lbl = r'\b(?:up|rais(?:e|ed|ing)|retract(?:ed|ing)?)\b'
    down_lbl = r'\b(?:down|lower(?:ed|ing)?|extend(?:ed|ing)?)\b'
    flap_match = re.search(r'\bflap(?:s)?\b', text)
    if flap_match:
        after_flap = text[flap_match.end():]
        is_retract = bool(re.search(up_cmd, text))
        for mode in ('combat', 'copmbat', 'takeoff', 'auto', 'landing', 'approach', 'take-off'):
            if (mode in after_flap or (not is_retract and re.search(rf'\b{mode}\s+flap(?:s)?\b', text))) and mode[:4] not in label:
                return 'flap_mode_mismatch'
    if (re.search(up_cmd, text) and re.search(down_lbl, label)) or (re.search(down_cmd, text) and re.search(up_lbl, label)):
        return 'opposite_direction'
    return ''
