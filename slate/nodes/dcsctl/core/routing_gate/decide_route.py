def decide_route(
    user_text: str,
    local_enabled: bool,
    cloud_configured: bool,
    context: RouteContext,
) -> RouteDecision:
    if not local_enabled:
        return RouteDecision(target='cloud', local_mode='none', reason='local_disabled')
    words = re.findall(r"[A-Za-z0-9']+", user_text)
    is_compound = bool(_COMPOUND_RE.search(user_text)) or (',' in user_text and len(words) > 3)
    power = normalize_power_mode(user_text)
    reason = ''
    if is_question_or_negated_action(user_text):
        reason = 'question_or_negated'
    elif is_compound:
        reason = 'compound_request'
    elif power is not None:
        return RouteDecision(target='local', local_mode='power', reason='power_preset', power_mode=power, allowed_tools=('set_power_mode', 'escalate'))
    elif not words or len(words) > LOCAL_MAX_WORDS:
        reason = 'length_out_of_bounds'
    elif context.no_aa_radar and bool(_LOCK_QUERY_RE.search(user_text)):
        reason = 'non_radar_safety'
    elif _OPS_OR_COMPLEX_RE.search(user_text):
        reason = 'ops_or_tactical'
    elif not context.candidates:
        reason = 'no_candidates'
    else:
        return RouteDecision(target='local', local_mode='command', reason='simple_imperative', allowed_tools=('execute_command', 'escalate'))
    if cloud_configured:
        return RouteDecision(target='cloud', local_mode='none', reason=reason)
    return RouteDecision(target='local', local_mode='none', reason=f'local_only_{reason}')
