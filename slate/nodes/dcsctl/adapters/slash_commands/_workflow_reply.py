def _workflow_reply(profile: Path, raw_query: str) -> str:
    cleaned = raw_query.strip()
    first, _, rest = cleaned.partition(' ')
    prefixes = ('F-14', 'F14', 'F-15', 'F15', 'FA-18', 'FA18', 'F-18', 'F18', 'F/A-18', 'HORNET', 'F-16', 'A-10', 'P-51', 'TF-51', 'SU-', 'MIG-', 'TOMCAT', 'EAGLE', 'MUSTANG')
    has_ac = bool(first) and ((profile / 'dcsctl' / f'catalog-{dcs_tools.normalize_aircraft(first)}.tsv').is_file() or first.upper().startswith(prefixes))
    ac = first if has_ac else ''
    topic = rest.strip() if has_ac else cleaned

    if not topic:
        listing = dcs_tools.list_workflows(profile, ac)
        rows = [f"Workflows ({listing['aircraft']}):"]
        for w in listing.get('workflows', []):
            rows.append(f"- {w['workflow_id']} [{w['aircraft_family']}]: {w['title']} — {w['summary']}")
        rows.append('Use /workflow [aircraft] <topic> (e.g. /workflow f18 radar_lock or /workflow f14 carrier_launch).')
        return '\n'.join(rows)

    data = dcs_tools.get_workflow(profile, topic, ac)
    lines = [f"{data['title']} [{data['aircraft']}]", data['summary']]
    for step in data.get('steps', []):
        lines.append(f"\n{step['phase']}: {step['instruction']}")
        for ctrl in step.get('resolved_controls', []):
            binds = ', '.join(ctrl.get('bindings') or []) or 'Unbound'
            lines.append(f"  • {ctrl['label']}: {binds}")
        if step.get('telemetry_checks'):
            lines.append(f"  • Verify: {', '.join(step['telemetry_checks'])}")
    return '\n'.join(lines)
