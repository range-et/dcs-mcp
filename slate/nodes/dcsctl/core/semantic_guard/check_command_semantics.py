def check_command_semantics(user_text: str, control_label: str, control_interface: str, control_value: Any = None) -> str:
    dest = is_destructive_request(user_text, control_label, control_value) or is_mechanical_lock_mismatch(user_text, control_label)
    if dest:
        return dest
    if is_question_or_negated_action(user_text):
        return 'question_or_negated'
    text = user_text.lower().strip()
    label = re.split(r'\belse\b', control_label.lower(), maxsplit=1)[0]
    up_re = r'\b(?:up|raise|raised|retract|retracted)\b'
    down_re = r'\b(?:down|lower|lowered|extend|extended)\b'
    has_up = bool(re.search(up_re, text))
    has_down = bool(re.search(down_re, text))
    if has_up and has_down:
        uv = bool(re.search(r'\b(?:raise|retract)\b', text))
        dv = bool(re.search(r'\b(?:lower|extend)\b', text))
        req_up = uv and not dv
        req_down = dv and not uv
    else:
        req_up = has_up
        req_down = has_down
    flap_match = re.search(r'\bflap(?:s)?\b', text)
    if flap_match:
        if 'half' in label and req_up:
            return 'flap_mode_mismatch'
        if not req_up:
            after_flap = text[flap_match.end():]
            modes = ('combat', 'copmbat', 'takeoff', 'take-off', 'auto', 'automatic', 'landing', 'approach')
            land_ok = 'land' in label or 'full' in label or ('down' in label and not re.search(up_re, label))
            missing = {m[:4] for m in modes if not (land_ok if m[:4] == 'land' else m[:4] in label)}
            pre = re.search(r'\b(combat|copmbat|takeoff|take-off|landing|approach)\s+flaps?\b', text)
            if (re.search(r'\bhalf\b', text) and 'half' not in label) or any(re.search(rf'\b{re.escape(m)}\b', after_flap) and m[:4] in missing for m in modes) or (pre and pre.group(1)[:4] in missing):
                return 'flap_mode_mismatch'
    if (req_up and re.search(down_re, label)) or (req_down and re.search(up_re, label)):
        return 'opposite_direction'
    return ''
