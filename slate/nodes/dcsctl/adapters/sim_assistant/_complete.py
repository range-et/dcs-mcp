def _complete(model: str, key: str, messages: list[dict[str, Any]], local: bool = False) -> dict[str, Any]:
    if local:
        payload = _local_payload(messages)
        url = 'http://127.0.0.1:8001/v1/chat/completions'
        headers = {'Content-Type': 'application/json'}
    else:
        payload = {'model': model, 'messages': messages, 'tools': schemas(), 'parallel_tool_calls': True, 'max_tokens': 2500, 'tool_choice': 'auto'}
        url = 'https://openrouter.ai/api/v1/chat/completions'
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}

    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method='POST')
    handlers = [NoRedirect(), urllib.request.ProxyHandler({})] if local else [NoRedirect()]

    with urllib.request.build_opener(*handlers).open(request, timeout=12 if local else 45) as response:
        raw = response.read(131073)
        if len(raw) > 131072:
            raise ValueError('Provider response exceeded the size limit.')

    message = json.loads(raw)['choices'][0]['message']
    if not isinstance(message, dict):
        raise ValueError('Invalid provider message.')

    if local:
        selection = json.loads(message['content'])
        if not isinstance(selection, dict) or set(selection) != {'name', 'arguments'}:
            raise ValueError('Invalid local tool selection.')
        return {'role': 'assistant', 'tool_calls': [{'id': 'local_' + str(len(messages)), 'type': 'function', 'function': {'name': selection['name'], 'arguments': json.dumps(selection['arguments'])}}]}

    return message
