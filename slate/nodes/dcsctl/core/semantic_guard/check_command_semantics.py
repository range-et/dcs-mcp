def check_command_semantics(user_text: str, control_label: str, control_interface: str = '', control_value: Any = None, aircraft: str = '') -> str:
    if is_question_or_negated_action(user_text):
        return 'question_or_negated'
    mlm = is_mechanical_lock_mismatch(user_text, control_label, aircraft)
    g_st, g_det = evaluate_repeat_guard(user_text, control_label, control_value)
    guard = mlm or (g_det if g_st == 'mismatch' else ('repeat_call_required' if g_st == 'repeat_required' else ''))
    if guard:
        return guard
    text = user_text.lower().strip()
    label = re.split(r'\belse\b', control_label.lower(), maxsplit=1)[0]
    up_re = r'\b(?:up|raise|raised|retract|retracted)\b'
    down_re = r'\b(?:down|lower|lowered|extend|extended)\b'
    drop_down = bool(re.search(r'\bdrop(?:ped)?\b', text)) and bool(re.search(r'\b(?:gear|hook|tailhook|flaps?|boards?|brakes?|ramp|ladder)\b', text))
    has_up, has_down = bool(re.search(up_re, text)), bool(re.search(down_re, text)) or drop_down
    if has_up and has_down:
        uv, dv = bool(re.search(r'\b(?:raise|retract)\b', text)), bool(re.search(r'\b(?:lower|extend)\b', text)) or drop_down
        req_up, req_down = uv and not dv, dv and not uv
    else:
        req_up, req_down = has_up, has_down
    flap_match = re.search(r'\bflaps?\b', text)
    if flap_match:
        bad_flap = 'half' in label and req_up
        if not req_up:
            after = text[flap_match.end():]
            modes = ('combat', 'copmbat', 'takeoff', 'take-off', 'auto', 'automatic', 'landing', 'approach')
            land_ok = 'land' in label or 'full' in label or ('down' in label and not re.search(up_re, label))
            miss = {m[:4] for m in modes if not (land_ok if m[:4] == 'land' else m[:4] in label)}
            pre = re.search(r'\b(combat|copmbat|takeoff|take-off|landing|approach)\s+flaps?\b', text)
            bad_flap = bool(re.search(r'\bhalf\b', text) and 'half' not in label) or any(re.search(rf'\b{re.escape(m)}\b', after) and m[:4] in miss for m in modes) or bool(pre and pre.group(1)[:4] in miss)
        if bad_flap:
            return 'flap_mode_mismatch'
    has_on = bool(re.search(r'\bon\b', text))
    has_off = bool(re.search(r'\boff\b', text)) and not bool(re.search(r'\btake\s+off\b', text))
    req_on, req_off = has_on and not has_off, has_off and not has_on
    lbl_on, lbl_off = bool(re.search(r'\bon\b', label)), bool(re.search(r'\boff\b', label))
    is_multi = control_interface == 'set_state' or bool(re.search(r'/|\b(?:bright|brt|dim|norm|steady|flash|high|low|auto|arm-off|off-arm|inc|increase|cycle|toggle)\b', label))
    if (not is_multi and ((req_up and re.search(down_re, label)) or (req_down and re.search(up_re, label)) or (req_on and ((lbl_off and not lbl_on) or label.startswith('decrease ') or bool(re.search(r'-\s*down\b', label)))) or (req_off and lbl_on and not lbl_off))):
        return 'opposite_direction'
    return ''
