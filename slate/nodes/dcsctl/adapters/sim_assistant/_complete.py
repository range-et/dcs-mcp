def _complete(
    model: str,
    key: str,
    messages: list[dict[str, Any]],
    local: bool = False,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    offered = tools if tools is not None else schemas()
    custom_url = '' if local else os.environ.get('DCSCTL_LLM_URL', '').strip()
    if local:
        payload = _local_payload(messages, offered)
        url = 'http://127.0.0.1:8001/v1/chat/completions'
        headers = {'Content-Type': 'application/json'}
        handlers = [NoRedirect(), urllib.request.ProxyHandler({})]
    else:
        payload = {'model': model, 'messages': messages, 'tools': offered, 'parallel_tool_calls': False, 'max_tokens': 2500, 'tool_choice': 'auto'}
        ml = model.lower()
        if 'gemini-3' in ml and 'flash' in ml:
            payload['reasoning'] = {'effort': 'minimal'}
        elif ('deepseek' in ml or 'gemini-2.5' in ml) and 'flash' in ml:
            payload['reasoning'] = {'enabled': False}
        url = custom_url or 'https://openrouter.ai/api/v1/chat/completions'
        headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
        handlers = [NoRedirect(), urllib.request.ProxyHandler({})] if custom_url else [NoRedirect()]
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method='POST')
    with urllib.request.build_opener(*handlers).open(request, timeout=12 if local else (90 if custom_url else 45)) as response:
        raw = response.read(131073)
        if len(raw) > 131072:
            raise ValueError('Provider response exceeded the size limit.')
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError('Invalid provider payload.')
        _LAST_USAGE.value = body.get('usage') if isinstance(body.get('usage'), dict) else None
        message = body['choices'][0]['message']
        if not isinstance(message, dict):
            raise ValueError('Invalid provider message.')
        if local:
            selection = json.loads(message['content'])
            if not isinstance(selection, dict) or set(selection) != {'name', 'arguments'}:
                raise ValueError('Invalid local tool selection.')
            return {'role': 'assistant', 'tool_calls': [{'id': 'local_' + str(len(messages)), 'type': 'function', 'function': {'name': selection['name'], 'arguments': json.dumps(selection['arguments'])}}]}
        return message
