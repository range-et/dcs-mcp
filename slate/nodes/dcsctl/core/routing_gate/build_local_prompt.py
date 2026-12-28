def build_local_prompt(
    decision: RouteDecision,
    context: RouteContext,
    user_text: str = "",
) -> str:
    if decision.local_mode == "power":
        parts = [LOCAL_SYSTEM_POWER]
        if context.aircraft:
            parts.append(f"Aircraft: {context.aircraft}")
        parts.append(f"Normalized mode: {decision.power_mode}")
        return "\n".join(parts)
    if decision.local_mode == "checklist":
        act, proc, cmode = [*decision.shortcut_hint.split("|"), "", "", "coach"][:3]
        parts = [LOCAL_SYSTEM_CHECKLIST]
        if context.aircraft:
            parts.append(f"Aircraft: {context.aircraft}")
        parts.append(f"Suggested call: action={act!r}, procedure={proc!r}, coach_mode={cmode!r}")
        return "\n".join(parts)
    if decision.local_mode == "vector":
        parts = [LOCAL_SYSTEM_VECTOR]
        if context.aircraft:
            parts.append(f"Aircraft: {context.aircraft}")
        parts.append(f"Suggested target: {decision.shortcut_hint or 'bandit'}")
        return "\n".join(parts)
    if decision.local_mode == "command":
        parts = [LOCAL_SYSTEM_COMMAND]
        if context.aircraft:
            parts.append(f"Aircraft: {context.aircraft}")
        if context.flight_state:
            parts.append(context.flight_state.split(",", 1)[0])
        parts.append("Installed controls:")
        want_axis = bool(_AXIS_REQUEST_RE.search(user_text))
        direct = [c for c in context.candidates if "[workflow" not in c]
        non_axis = [c for c in context.candidates if "[workflow axis" not in c]
        pool = direct if (direct and not want_axis) else (list(context.candidates) if (want_axis or not non_axis) else non_axis)
        parts.extend(pool[:LOCAL_MAX_CANDIDATES])
        return "\n".join(parts)
    return ""
