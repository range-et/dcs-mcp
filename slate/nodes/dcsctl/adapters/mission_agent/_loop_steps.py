def _loop_steps(  # noqa: PLR0913, PLR0917
    store: ChatStore,
    settings: Any,
    tools: mission_tools.MissionTools,
    recorder: Recorder,
    model: str,
    key: str,
    limits: AgentLimits,
    started: float,
    messages: list[dict[str, Any]],
) -> dict[str, Any]:
    for step in range(limits.max_steps):
        if tools.stop.is_set() or time.monotonic() - started >= limits.max_seconds:
            break
        if store.settings() != settings:
            raise InvalidInputError("Settings changed during the mission run.")
        before = time.monotonic()
        message = complete(model, key, messages, limits)
        provider = message.pop("_provider", {})
        recorder.append(
            "model",
            {
                "step": step,
                "seconds": time.monotonic() - before,
                "provider": provider,
                "message": message,
            },
        )
        if tools.stop.is_set() or time.monotonic() - started >= limits.max_seconds:
            break
        parsed = _parse_calls(message.get("tool_calls"))
        messages.append(message)
        outcome = _dispatch_calls(tools, recorder, step, parsed, messages)
        if outcome is not None:
            return outcome
    return {"outcome": "limit_reached", "verification": "not_completed"}
