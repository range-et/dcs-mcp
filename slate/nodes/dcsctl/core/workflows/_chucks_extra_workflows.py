def _chucks_extra_workflows() -> tuple[WorkflowSpec, ...]:
    return tuple(
        WorkflowSpec(
            workflow_id=wid,
            aircraft_family=fam,
            title=title,
            summary=summary,
            tags=tags,
            tool_protocol=PROTOCOL_NOTE,
            steps=tuple(
                WorkflowStep(phase=p, instruction=i, control_queries=cq, telemetry_checks=tc)
                for p, i, cq, tc in raw_steps
            )
        )
        for wid, fam, title, summary, tags, raw_steps in CHUCKS_EXTRA_ROWS
    )
