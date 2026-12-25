def _finish(  # noqa: PLR0913, PLR0917 - explicit prompt, selection and cancellation
    store: ChatStore,
    key: tuple[str, str],
    prompt: Prompt,
    tool: Tool,
    value_text: str | None,
    stop: threading.Event,
) -> str:
    reason = dcs_tools.describe(tool)["unavailable"]
    if reason:
        return f"{tool.label}: unavailable — {reason}."
    if tool.value_schema and value_text is None:
        prompt.tools, prompt.value = (tool,), True
        _remember(key, prompt)
        return f"{tool.label} — enter value: {tool.value_schema}\n/cancel to cancel."
    value = _value(value_text, tool) if value_text is not None and tool.value_schema else None
    # Consume before dispatch: failures/uncertain sends are never replayed by a later answer.
    with _lock:
        _pending.pop(key, None)
    return dcs_tools.execute(
        store.settings(), dcs_tools.command_id(tool), value, prompt.aircraft, prompt.session, stop
    )
