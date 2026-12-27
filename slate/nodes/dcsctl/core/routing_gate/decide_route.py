def decide_route(
    user_text: str,
    local_enabled: bool,
    cloud_configured: bool,
    context: RouteContext,
) -> RouteDecision:
    if not local_enabled:
        return RouteDecision(target='cloud', local_mode='none', reason='local_disabled')
    words = re.findall(r"[A-Za-z0-9']+", user_text)
    is_repeat_ok = evaluate_repeat_guard(user_text)[0] == 'satisfied'
    is_fox = bool(re.search(r'\bfox[\s-]*(?:1|2|3|one|two|to|too|three)\b|\b(?:rifle|magnum|bruiser|pickle)\b', user_text, re.I))
    is_compound = bool(_COMPOUND_RE.search(user_text)) or ((',' in user_text) and not is_repeat_ok)
    power = None if is_destructive_request(user_text) else normalize_power_mode(user_text)
    checks = (
        (is_question_or_negated_action(user_text), 'question_or_negated'),
        (is_compound, 'compound_request'),
        (is_fox, 'weapon_brevity'),
        (not words or len(words) > LOCAL_MAX_WORDS, 'length_out_of_bounds'),
        (context.no_aa_radar and bool(_LOCK_QUERY_RE.search(user_text)), 'non_radar_safety'),
        (bool(_OPS_OR_COMPLEX_RE.search(user_text)), 'ops_or_tactical'),
        (not context.aircraft, 'no_aircraft'),
    )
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
    if cloud_configured:
        return RouteDecision(target='cloud', local_mode='none', reason=reason)
    return RouteDecision(target='local', local_mode='none', reason=f'local_only_{reason}')
