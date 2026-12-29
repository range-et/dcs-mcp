def _run_turn_calls(
    store: ChatStore,
    settings: Any,
    calls: list[dict[str, Any]],
    key: str,
    local: bool,
    discovered: dict[str, tuple[str, str, str, str]],
    stop: threading.Event,
    text: str,
    observed_live: bool,
    chat: str,
    executed: list[str],
    messages: list[dict[str, Any]],
    on_progress: Callable[[str], None] | None,
    step_calls: list[dict[str, Any]] | None = None,
) -> tuple[str | None, bool, bool]:
    for item in calls:
        fn = item['function']
        tname = fn.get('name', 'tool')
        if on_progress:
            on_progress(f'Running {tname}…')
        done, local, res = _step_tool(store, settings, item, key, local, discovered, stop, text, observed_live, chat, bool(executed))
        if step_calls is not None:
            raw_a = fn.get('arguments', '')
            try:
                parsed_a = json.loads(raw_a) if isinstance(raw_a, str) else raw_a
            except (TypeError, ValueError):
                parsed_a = raw_a
            step_calls.append({'id': str(item.get('id', '')), 'name': tname, 'arguments': parsed_a, 'result': res, 'final_reply': done})
        if _is_live_observation(tname, res):
            observed_live = True
        if 'executed' in res:
            executed.append(str(res['executed']))
        if len(executed) >= MAX_CHAIN_ACTIONS:
            return ' -> '.join(executed), local, observed_live
        if done is not None:
            return (' -> '.join([*executed, done]) if executed else done), local, observed_live
        messages.append({'role': 'tool', 'tool_call_id': item['id'], 'content': json.dumps(res)})
    return None, local, observed_live
