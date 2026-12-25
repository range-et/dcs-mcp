def get_workflow(profile: Path, workflow: str, aircraft: str = "") -> dict[str, Any]:
    if not workflow.strip():
        raise InvalidInputError('Workflow name or topic is required.')
    try:
        ctx = resolve_aircraft(profile, aircraft)
        ac, sess, live = ctx['aircraft'], ctx['session'], bool(ctx['live'])
    except (DcsctlError, OSError):
        pre = find_workflow_spec(workflow, aircraft)
        if pre is None:
            raise InvalidInputError('Specify an aircraft (e.g. F-15C, F-14B, F-16C, P-51D) or valid workflow topic.') from None
        ac, sess, live = pre.aircraft_family, 'offline', False
    spec = find_workflow_spec(workflow, ac)
    if spec is None:
        avail = ', '.join(w.workflow_id for w in list_workflow_specs(ac)) or 'none'
        raise InvalidInputError(f"No workflow matching '{workflow}' for {ac}. Available: {avail}.")
    title = spec.title
    if spec.aircraft_family == 'F-15C' and ac != 'F-15C':
        title = title.replace('F-15C / FC3', f'{ac} (FC3)').replace('F-15C', f'{ac} (FC3)')
    hydrated_steps, flat_commands = _hydrate_workflow_steps(control_entries(profile, ac), spec.steps)
    return {
        'aircraft': ac,
        'session': sess,
        'live': live,
        'workflow_id': spec.workflow_id,
        'aircraft_family': spec.aircraft_family,
        'title': title,
        'summary': spec.summary,
        'tool_protocol': spec.tool_protocol,
        'steps': hydrated_steps,
        'commands': flat_commands,
    }
