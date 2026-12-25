def step_verified(
    step: WorkflowStep, telemetry: dict[str, float | int | str | bool]
) -> bool:
    if not step.telemetry_checks:
        return False
    return all(evaluate_telemetry_check(chk, telemetry) for chk in step.telemetry_checks)
