def resolve_jester_action(aircraft: str, action: str) -> tuple[str, float, str]:
    if aircraft not in F14:
        raise InvalidInputError(f'Jester/Iceman requires an F-14 variant (active: {aircraft or "none"}).')
    key = '_'.join(action.strip().lower().replace('-', ' ').split())
    if key not in JESTER_ACTIONS:
        avail = ', '.join(sorted(JESTER_ACTIONS))
        raise InvalidInputError(f'Unknown Jester/Iceman action: {action!r}. Available: {avail}.')
    cmd_id, val, lbl = JESTER_ACTIONS[key]
    if (key.startswith('bu_') or 10036 <= int(cmd_id) <= 10047) and aircraft != 'F-14BU':
        raise InvalidInputError(f'Action {key!r} is only available on F-14BU (active: {aircraft}).')
    return (cmd_id, val, lbl)
