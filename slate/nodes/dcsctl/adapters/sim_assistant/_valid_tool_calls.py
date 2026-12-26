def _valid_tool_calls(calls: Any) -> bool:
    return isinstance(calls, list) and 1 <= len(calls) <= 8 and all(isinstance(c, dict) and isinstance(c.get('id'), str) and c.get('type') == 'function' and isinstance(c.get('function'), dict) for c in calls) and (len(calls) == 1 or all(c['function'].get('name') in _READONLY_TOOLS for c in calls))
