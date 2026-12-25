def _workflow_reply(profile: Path, raw_query: str) -> str:
    cleaned = raw_query.strip()
    ac, topic = split_aircraft_query(cleaned)
    if not ac:
        first, _, tail = cleaned.partition(' ')
        if first and (profile / 'dcsctl' / f'catalog-{dcs_tools.normalize_aircraft(first)}.tsv').is_file():
            ac, topic = first, tail.strip()
    if not topic:
        listing = dcs_tools.list_workflows(profile, ac)
        rows = [f"Workflows ({listing['aircraft']}):"]
        for w in listing.get('workflows', []):
            rows.append(f"- {w['workflow_id']} [{w['aircraft_family']}]: {w['title']} — {w['summary']}")
        rows.append('Use /workflow [aircraft] <topic> (e.g. /workflow f16 cold_start or /workflow f18 radar_lock).')
        return '\n'.join(rows)
    try:
        data = dcs_tools.get_workflow(profile, topic, ac)
    except DcsctlError as exc:
        return str(exc)
    lines = [f"{data['title']} [{data['aircraft']}]", data['summary']]
    for step in data.get('steps', []):
        lines.append(f"\n{step['phase']}: {step['instruction']}")
        for ctrl in step.get('resolved_controls', []):
            binds = ', '.join(ctrl.get('bindings') or []) or 'Unbound'
            lines.append(f"  • {ctrl['label']}: {binds}")
        if step.get('telemetry_checks'):
            lines.append(f"  • Verify: {', '.join(step['telemetry_checks'])}")
    return '\n'.join(lines)
