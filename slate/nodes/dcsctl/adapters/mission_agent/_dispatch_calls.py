def _dispatch_calls(tools: mission_tools.MissionTools, recorder: Recorder, step: int, parsed: list[tuple[str, str, dict[str, Any]]], messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    readonly = {'search_commands', 'get_workflow', 'flight_observe', 'mission_briefing'}
    rejected = len(parsed) > 1 and any(name not in readonly for _, name, _ in parsed)
    finished = None
    for ident, name, arguments in parsed:
        recorder.append('tool_request', {'step': step, 'name': name, 'arguments': arguments})
        try:
            if rejected:
                raise InvalidInputError('Batch not sent. Use one mission-changing tool per reply.')
            value = tools.call(name, arguments)
        except (DcsctlError, OSError, ValueError) as exc:
            value = {'error': str(exc), 'retry': 'Never assume an uncertain action was not sent.'}
        recorder.append('tool_result', {'step': step, 'name': name, 'result': value})
        messages.append({'role': 'tool', 'tool_call_id': ident, 'content': json.dumps(value)})
        if name == 'finish' and isinstance(value, dict) and 'outcome' in value:
            finished = value
    return finished
