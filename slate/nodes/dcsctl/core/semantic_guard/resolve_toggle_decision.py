def resolve_toggle_decision(user_text: str, control_label: str, observed_state: int | None) -> tuple[bool, str]:
    text_lower = user_text.lower()
    has_on = bool(re.search(r'\bon\b', text_lower))
    has_off = bool(re.search(r'\boff\b', text_lower))

    if has_on and not has_off:
        desired = 1
    elif has_off and not has_on:
        desired = 0
    else:
        desired = None

    if desired in (0, 1):
        if observed_state in (0, 1):
            if desired == observed_state:
                return (False, f'{control_label}: already {"ON" if desired else "OFF"} (observed).')
            else:
                return (True, f'Toggling {control_label} to {"ON" if desired else "OFF"}.')
        else:
            return (True, f'{control_label}: toggle-only control (state unverified).')
    else:
        return (True, '')
