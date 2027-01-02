def schemas() -> list[dict[str, Any]]:
    return [
        {
            'type': 'function',
            'function': {
                'name': n,
                'description': d,
                'parameters': {
                    'type': 'object',
                    'properties': p,
                    'required': [k for k in p if k not in _OPTIONAL_TOOL_KEYS],
                    'additionalProperties': False
                }
            }
        }
        for n, d, p in _TOOL_DEFINITIONS
    ]
