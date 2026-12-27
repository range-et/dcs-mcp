def filter_tools_for_route(
    decision: RouteDecision,
    tools: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not decision.allowed_tools:
        return tools
    allowed = set(decision.allowed_tools)
    out: list[dict[str, Any]] = []
    for t in tools:
        fn = t.get('function')
        if not isinstance(fn, dict) or fn.get('name') not in allowed:
            continue
        params = fn.get('parameters')
        if isinstance(params, dict) and isinstance(params.get('properties'), dict) and 'more_steps' in params['properties']:
            props = {k: v for k, v in params['properties'].items() if k != 'more_steps'}
            req = [k for k in params.get('required', []) if k != 'more_steps'] if isinstance(params.get('required'), list) else None
            new_p = {**params, 'properties': props}
            if req is not None:
                new_p['required'] = req
            out.append({**t, 'function': {**fn, 'parameters': new_p}})
        else:
            out.append(t)
    return out
