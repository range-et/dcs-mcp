def _hydrate_workflow_steps(entries: tuple[ControlEntry, ...], steps: tuple[Any, ...]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    seen_ids: set[str] = set()
    flat_commands: list[dict[str, Any]] = []
    hydrated_steps: list[dict[str, Any]] = []

    for step in steps:
        resolved: list[dict[str, Any]] = []
        step_seen: set[str] = set()

        for q in step.control_queries:
            matches = search_entries(entries, q, limit=2)
            if not any(m.bindings for m in matches):
                matches = [*matches[:1], *search_entries(entries, q, limit=1, only_bound=True)]

            for entry in matches:
                row = {
                    'id': entry.control_id,
                    'label': entry.label,
                    'source': entry.source,
                    'interface': entry.interface,
                    'bindings': list(entry.bindings),
                    'value_hint': entry.value_hint,
                    'unavailable': entry.unavailable
                }
                if entry.control_id not in step_seen:
                    step_seen.add(entry.control_id)
                    resolved.append(row)
                if entry.control_id not in seen_ids:
                    seen_ids.add(entry.control_id)
                    flat_commands.append(row)

        hydrated_steps.append({
            'phase': step.phase,
            'instruction': step.instruction,
            'control_queries': list(step.control_queries),
            'resolved_controls': resolved,
            'telemetry_checks': list(step.telemetry_checks)
        })

    return hydrated_steps, flat_commands
