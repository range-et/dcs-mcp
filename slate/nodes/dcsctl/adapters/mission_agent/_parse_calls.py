def _parse_calls(calls: Any) -> list[tuple[str, str, dict[str, Any]]]:
    if not isinstance(calls, list) or not 1 <= len(calls) <= 16:
        raise ValueError("Expected 1-16 model tool calls.")
    parsed: list[tuple[str, str, dict[str, Any]]] = []
    for item in calls:
        if (
            not isinstance(item, dict)
            or item.get("type") != "function"
            or not isinstance(item.get("id"), str)
        ):
            raise ValueError("Invalid model tool call.")
        function = item.get("function")
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            raise ValueError("Invalid model tool function.")
        arguments = json.loads(function["arguments"])
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object.")
        parsed.append((item["id"], function["name"], arguments))
    return parsed
