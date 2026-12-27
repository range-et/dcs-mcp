def highlight_for_step(
    profile: Path,
    step: WorkflowStep,
    switches: tuple[ClickableSwitch, ...],
) -> str:
    try:
        for query in step.control_queries:
            matches = find_clickable_switch(switches, query, limit=1)
            if matches:
                send_highlight(profile, COACH_HIGHLIGHT_ID, matches[0].element_name)
                return matches[0].element_name
        clear_highlight(profile, COACH_HIGHLIGHT_ID)
        return ''
    except (DcsctlError, OSError):
        return ''
