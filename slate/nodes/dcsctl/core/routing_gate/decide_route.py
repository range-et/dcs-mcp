def decide_route(user_text: str, local_enabled: bool, cloud_configured: bool, context: RouteContext) -> RouteDecision:
    _ = (user_text, context)
    if not local_enabled:
        return RouteDecision(target='cloud', local_mode='none', reason='local_disabled')
    if cloud_configured:
        return RouteDecision(target='cloud', local_mode='none', reason='cloud_direct')
    return RouteDecision(target='local', local_mode='none', reason='local_only_full_tools')
