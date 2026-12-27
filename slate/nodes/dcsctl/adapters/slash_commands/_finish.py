def _finish(
    store: ChatStore,
    key: tuple[str, str],
    prompt: Prompt,
    tool: Tool,
    value_text: str | None,
    stop: threading.Event,
    user_text: str = "",
) -> str:
    reason = dcs_tools.describe(tool)["unavailable"]
    if reason:
        return f"{tool.label}: unavailable — {reason}."
    if tool.value_schema and value_text is None:
        prompt.tools, prompt.value = (tool,), True
        _remember(key, prompt)
        return f"{tool.label} — enter value: {tool.value_schema}\n/cancel to cancel."
    value = _value(value_text, tool) if value_text is not None and tool.value_schema else None
    with _lock:
        _pending.pop(key, None)
    settings = store.settings()
    cid = dcs_tools.command_id(tool)
    g_st, g_msg = evaluate_repeat_guard(user_text, tool.label, value)
    if g_st == "mismatch":
        return f"{tool.label}: blocked ({g_msg})."
    if g_st == "repeat_required" and getattr(settings, "confirm_destructive", True):
        return g_msg
    return dcs_tools.execute(settings, cid, value, prompt.aircraft, prompt.session, stop, user_text=user_text)
