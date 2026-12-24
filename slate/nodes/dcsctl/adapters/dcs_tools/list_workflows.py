def list_workflows(profile: Path, aircraft: str = "") -> dict[str, Any]:
    ac, sess, live = '', 'offline', False
    try:
        ctx = resolve_aircraft(profile, aircraft)
        ac, sess, live = ctx['aircraft'], ctx['session'], bool(ctx['live'])
    except (DcsctlError, OSError):
        ac = normalize_aircraft(aircraft)
    specs = list_workflow_specs(ac)
    items = [
        {
            'workflow_id': w.workflow_id,
            'aircraft_family': w.aircraft_family,
            'title': w.title,
            'summary': w.summary,
            'tags': list(w.tags),
            'step_count': len(w.steps)
        }
        for w in specs
    ]
    return {
        'aircraft': ac or 'all',
        'session': sess,
        'live': live,
        'total': len(items),
        'workflows': items
    }
