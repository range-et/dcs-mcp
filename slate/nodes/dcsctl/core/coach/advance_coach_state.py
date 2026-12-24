def advance_coach_state(
    state: CoachState,
    workflow: WorkflowSpec,
    telemetry: dict[str, float | int | str | bool],
    *,
    force: bool = False,
) -> tuple[CoachState, str]:
    if state.completed or state.step_index >= len(workflow.steps):
        return state.model_copy(update={"completed": True}), f"{workflow.title}: already complete."
    current = workflow.steps[state.step_index]
    if not force and not step_verified(current, telemetry):
        return state, f"Step {state.step_index + 1}/{len(workflow.steps)} ({current.phase}): {current.instruction}"
    nxt = state.step_index + 1
    if nxt >= len(workflow.steps):
        done = state.model_copy(update={"step_index": nxt, "completed": True, "active_highlight": ""})
        return done, f"{workflow.title}: all {len(workflow.steps)} steps verified and complete."
    upcoming = workflow.steps[nxt]
    updated = state.model_copy(update={"step_index": nxt, "active_highlight": ""})
    return updated, f"Verified {current.phase}. Next ({nxt + 1}/{len(workflow.steps)} — {upcoming.phase}): {upcoming.instruction}"
