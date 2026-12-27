def _local_payload(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    definitions = [tool['function'] for tool in (tools if tools is not None else schemas())]
    schema = {
        'oneOf': [
            {
                'type': 'object',
                'properties': {
                    'name': {'const': t['name']},
                    'arguments': t['parameters']
                },
                'required': ['name', 'arguments'],
                'additionalProperties': False
            }
            for t in definitions
        ]
    }
    base = messages[0]['content'] if messages and messages[0].get('role') == 'system' else SYSTEM
    sys_prompt = base + '\nChoose exactly one tool as JSON with name and arguments. Tool definitions: ' + json.dumps(definitions)
    transcript: list[dict[str, Any]] = [{'role': 'system', 'content': sys_prompt}]
    for msg in messages[1:]:
        if msg['role'] == 'tool':
            transcript.append({'role': 'user', 'content': 'Tool result: ' + msg['content']})
        elif msg.get('tool_calls'):
            transcript.append({'role': 'assistant', 'content': json.dumps(msg['tool_calls'])})
        else:
            transcript.append(msg)
    return {
        'model': 'lfm',
        'messages': transcript,
        'temperature': 0,
        'max_tokens': 900,
        'response_format': {'type': 'json_object', 'schema': schema}
    }
