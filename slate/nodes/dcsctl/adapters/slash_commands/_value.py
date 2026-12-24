def _value(text: str, tool: Tool) -> Any:
    schema = json.loads(tool.value_schema)
    if schema['type'] == 'string':
        return text
    stripped = text.strip()
    if stripped.endswith('%') and 'throttle' in tool.label.lower():
        return stripped
    try:
        return json.loads(text)
    except ValueError as exc:
        raise InvalidInputError('Enter a value in the displayed range, or /cancel.') from exc
