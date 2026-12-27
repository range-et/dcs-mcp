def _build_workflows_from_rows(rows: tuple[WorkflowRow, ...]) -> tuple[WorkflowSpec, ...]:
    specs = []
    for wid, fam, title, summary, tags, raw_steps, proto in rows:
        steps = []
        for ph, ins, q, chk in raw_steps:
            steps.append(WorkflowStep(phase=ph, instruction=ins, control_queries=q, telemetry_checks=chk))
        specs.append(WorkflowSpec(
            workflow_id=wid,
            aircraft_family=fam,
            title=title,
            summary=summary,
            tags=tags,
            steps=tuple(steps),
            tool_protocol=proto or PROTOCOL_NOTE
        ))
    return tuple(specs)
