def complete(
    model: str, key: str, messages: list[dict[str, Any]], limits: AgentLimits | None = None
) -> dict[str, Any]:
    options = limits or AgentLimits()
    payload: dict[str, Any] = {
        "model": model,
        "messages": provider_messages(messages),
        "tools": mission_tools.schemas(),
        "parallel_tool_calls": False,
        "tool_choice": "required",
        "temperature": 0,
        "max_tokens": options.max_response_tokens,
    }
    if options.reasoning_effort is not None:
        payload["reasoning"] = {"effort": options.reasoning_effort, "exclude": True}
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
        raw = response.read(524289)
    if len(raw) > 524288:
        raise ValueError("Provider response exceeds size limit.")
    data = json.loads(raw)
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("Provider returned no choices.")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ValueError("Provider returned no message.")
    # Retain protocol fields only; provider-private reasoning never enters logs/history.
    return {
        **{k: message[k] for k in ("role", "content", "tool_calls") if k in message},
        "_provider": {"model": data.get("model"), "usage": data.get("usage")},
    }
