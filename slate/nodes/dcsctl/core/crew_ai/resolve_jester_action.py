def resolve_jester_action(aircraft: str, action: str) -> tuple[str, float, str]:
    if aircraft not in F14:
        raise InvalidInputError(
            f"Jester/Iceman requires an F-14 variant (active: {aircraft or 'none'})."
        )
    key = "_".join(action.strip().lower().replace("-", " ").split())
    if key not in JESTER_ACTIONS:
        avail = ", ".join(sorted(JESTER_ACTIONS))
        raise InvalidInputError(f"Unknown Jester/Iceman action: {action!r}. Available: {avail}.")
    return JESTER_ACTIONS[key]
