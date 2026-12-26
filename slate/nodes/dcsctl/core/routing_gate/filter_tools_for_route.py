def filter_tools_for_route(
    decision: RouteDecision,
    tools: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not decision.allowed_tools:
        return tools
    allowed = set(decision.allowed_tools)
    return [t for t in tools if isinstance(t.get('function'), dict) and t['function'].get('name') in allowed]
