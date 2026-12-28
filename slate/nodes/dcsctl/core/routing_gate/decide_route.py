def decide_route(user_text: str, local_enabled: bool, cloud_configured: bool, context: RouteContext) -> RouteDecision:
    if not local_enabled:
        return RouteDecision(target='cloud', local_mode='none', reason='local_disabled')
    words = re.findall(r"[A-Za-z0-9']+", user_text)
    is_repeat_ok = evaluate_repeat_guard(user_text)[0] == 'satisfied'
    is_fox = bool(re.search(r'\bfox[\s-]*(?:1|2|3|one|two|to|too|three)\b|\b(?:rifle|magnum|bruiser|pickle)\b', user_text, re.I))
    is_compound = bool(_COMPOUND_RE.search(user_text)) or ((',' in user_text) and not is_repeat_ok)
    is_q_neg = is_question_or_negated_action(user_text)
    sc_kind, sc_hint = match_local_shortcut(user_text, context.no_aa_radar) if (context.aircraft and not is_compound and not is_fox and 0 < len(words) <= 10) else ('', '')
    if sc_kind == 'vector' and is_q_neg != 'negated' and (context.is_dcs or context.supports_power):
        return RouteDecision(target='local', local_mode='vector', reason='vector_shortcut', shortcut_hint=sc_hint, allowed_tools=('get_vector', 'escalate'))
    hard_neg = bool(re.search(r"\b(?:don['\u2019]?t|do\s+not|never|not|belay|disregard|negative)\b", user_text, re.I))
    coach_ok = (not is_q_neg) or (is_q_neg == 'negated' and sc_hint.startswith('cancel|') and not hard_neg) or (is_q_neg == 'question' and sc_hint.startswith('start|') and sc_hint.endswith('|coach') and not hard_neg)
    if sc_kind == 'checklist' and sc_hint and coach_ok:
        return RouteDecision(target='local', local_mode='checklist', reason='checklist_shortcut', shortcut_hint=sc_hint, allowed_tools=('coach_procedure', 'escalate'))
    power = None if is_destructive_request(user_text) else normalize_power_mode(user_text)
    checks = ((is_q_neg, 'question_or_negated'), (is_compound, 'compound_request'), (is_fox, 'weapon_brevity'), (not words or len(words) > LOCAL_MAX_WORDS, 'length_out_of_bounds'), (context.no_aa_radar and bool(_LOCK_QUERY_RE.search(user_text)), 'non_radar_safety'), (sc_kind == 'vector', 'vector_unsupported'), (bool(_OPS_OR_COMPLEX_RE.search(user_text)), 'ops_or_tactical'), (not context.aircraft, 'no_aircraft'))
    reason = next((r for cond, r in checks if cond), '')
    if not reason:
        if power is not None:
            if context.supports_power:
                return RouteDecision(target='local', local_mode='power', reason='power_preset', power_mode=power, allowed_tools=('set_power_mode', 'escalate'))
            reason = 'non_power_sim'
        elif _AXIS_REQUEST_RE.search(user_text):
            reason = 'axis_request'
        elif not context.candidates:
            reason = 'no_candidates'
        else:
            return RouteDecision(target='local', local_mode='command', reason='simple_imperative', allowed_tools=('execute_command', 'escalate'))
    return RouteDecision(target='cloud' if cloud_configured else 'local', local_mode='none', reason=reason if cloud_configured else f'local_only_{reason}')
