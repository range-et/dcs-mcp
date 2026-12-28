def format_coach_prompt(coach: CoachSession, boxed_element: str = "") -> str:
    if coach.completed or coach.current_index >= len(coach.steps):
        return f'Checklist complete: {coach.title}.'
    step = coach.steps[coach.current_index]
    total = len(coach.steps)
    num = coach.current_index + 1
    tag = f' [3D boxed: {boxed_element}]' if boxed_element else (
        f' [keybind: {step.keybind}]' if step.keybind else ''
    )
    tail = ' Click it to continue, or say do it / skip.' if (
        step.bios_field or step.flight_check
    ) else ' Say next or do it.'
    return f'Step {num}/{total} ({step.title}){tag}: {step.instruction}{tail}'
